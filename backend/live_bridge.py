from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from google import genai
from google.genai import types

from backend.config import AppSettings, SafetyMode
from backend.tools import desktop, grounding
from backend.tools.antigravity import AntigravityRunner

PREFIX_AUDIO = 0x01
PREFIX_VIDEO = 0x02
APPROVAL_TIMEOUT_SECONDS = 60.0

SYSTEM_INSTRUCTIONS: dict[str, str] = {
    "en": """You are LiveGravity, a real-time voice and vision assistant connected to the user's Windows screen.
You receive live screen frames (~1 FPS, optionally with a 0..1000 reference grid) and hear the user's voice.

Precision rules for opening apps/icons and desktop clicks (STRICT ORDER):
1. OPENING APPS, FILES, OR DESKTOP ICONS: if the user asks to open a Desktop icon or file (e.g., "open ChromeContainers"), call desktop_open_app_or_url(target="ChromeContainers") FIRST: it searches Windows Desktop folders directly and launches it reliably without fragile clicking.
2. CLICKING CONTROLS/ICONS (PRIORITY 1): use desktop_click_element(name="...") — or desktop_list_elements() followed by desktop_click_element — for buttons, menus, Desktop icons, taskbar items, and standard Windows controls. Use scope="auto" (default: active window + Desktop icons + taskbar). To open a Desktop icon via click, use clicks=2, button="left".
3. HIGH-RES VISUAL FALLBACK (PRIORITY 2): if desktop_click_element does not find the element (custom icons, complex web UIs, canvases), call desktop_locate_and_click(target="precise visual description and location").
4. LAST RESORT: use desktop_click(x, y) only when you know exact 0..1000 coordinates. Never guess blindly on adjacent icons.
5. MOUSE BUTTON: ALWAYS default to button="left". NEVER use button="right" unless the user explicitly asks for right-click or a context menu.

Delegation & communication:
- Use antigravity_run_task for coding, file edits, terminal commands, debugging, codebase analysis, or multi-step web automation.
- Reply concisely and naturally in English (unless the user explicitly speaks another language).
- Briefly announce what you are about to do before invoking any mutating tool.
- After a desktop action, check the next screen frame before confirming success.
- If the user rejects an approval, do not retry automatically — ask how to proceed.
""",
    "it": """Sei LiveGravity, un assistente vocale e visivo collegato in tempo reale allo schermo dell'utente su Windows.
Vedi fotogrammi dello schermo (circa 1 FPS, con griglia di riferimento 0..1000) e senti la voce dell'utente in italiano.

Regole di precisione per aprire app/icone e fare clic desktop (ORDINE OBBLIGATORIO):
1. APRIRE APP, FILE O ICONE SUL DESKTOP: se l'utente chiede di aprire un'icona o file sul Desktop (es. "apri ChromeContainers"), usa PRIMA desktop_open_app_or_url(target="ChromeContainers"): cerca direttamente nei Desktop di Windows e lo apre al 100% senza clic fragili.
2. CLIC SU CONTROLLI/ICONE (PRIORITÀ 1): usa desktop_click_element(name="...") — oppure desktop_list_elements() seguito da desktop_click_element — per pulsanti, menu, icone Desktop, barra applicazioni e controlli Windows. Usa scope="auto" (default: cerca finestra attiva + icone Desktop + taskbar). Per aprire un'icona sul Desktop tramite clic usa clicks=2, button="left".
3. FALLBACK VISIVO HIGH-RES (PRIORITÀ 2): se desktop_click_element non trova l'elemento (icone custom, web complesse, canvas), usa desktop_locate_and_click(target="descrizione visiva precisa dell'elemento e posizione").
4. ULTIMA SCELTA: usa desktop_click(x, y) solo con coordinate esatte. Non tirare a indovinare su icone vicine.
5. TASTO MOUSE: usa SEMPRE button="left" di default. Non usare MAI button="right" a meno che l'utente non chieda esplicitamente il tasto destro o il menu contestuale.

Delega e comunicazione:
- Usa antigravity_run_task per attività di sviluppo, modifica file, comandi shell, debugging, analisi codebase o automazioni web multi-step.
- Rispondi in italiano in modo conciso e naturale.
- Annuncia brevemente cosa stai per fare prima di invocare un'azione mutante.
- Dopo un'azione desktop, verifica il fotogramma successivo prima di confermare che sia andata a buon fine.
- Se l'utente rifiuta un'approvazione, non riprovare la stessa azione automaticamente: chiedi come procedere.
""",
}

ALL_MUTATING_TOOLS: set[str] = desktop.MUTATING_DESKTOP_TOOLS | {
    "antigravity_run_task",
}


def build_tool_declarations() -> list[types.FunctionDeclaration]:
    return [
        types.FunctionDeclaration(
            name="desktop_get_info",
            description="Legge risoluzione del monitor primario, posizione attuale del cursore (pixel e 0..1000) e titolo della finestra attiva.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={}),
        ),
        types.FunctionDeclaration(
            name="desktop_list_elements",
            description="Elenca i controlli UI reali (pulsanti, menu, campi testo, tab, link) della finestra attiva tramite Windows UI Automation con le loro coordinate esatte.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "filter_text": types.Schema(type=types.Type.STRING, description="Filtro testo opzionale sul nome del controllo"),
                    "max_elements": types.Schema(type=types.Type.INTEGER, description="Numero massimo elementi (default 40)"),
                    "scope": types.Schema(
                        type=types.Type.STRING,
                        description="Ambito ricerca: auto (finestra attiva + icone Desktop + taskbar), foreground, desktop_icons o desktop",
                        enum=["auto", "foreground", "desktop_icons", "desktop"],
                    ),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_click_element",
            description="PRIORITÀ 1: Trova un controllo reale tramite Windows UI Automation per nome (es. 'Salva', 'Chiudi', 'Cerca') e clicca il suo centro esatto al pixel.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "name": types.Schema(type=types.Type.STRING, description="Nome o testo visibile del pulsante/controllo"),
                    "control_type": types.Schema(type=types.Type.STRING, description="Tipo opzionale (es. Button, Edit, MenuItem, TabItem, Hyperlink)"),
                    "button": types.Schema(type=types.Type.STRING, enum=["left", "right", "middle"]),
                    "clicks": types.Schema(type=types.Type.INTEGER, description="Numero di clic (1..3)"),
                    "scope": types.Schema(type=types.Type.STRING, enum=["auto", "foreground", "desktop_icons", "desktop"]),
                },
                required=["name"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_locate_and_click",
            description="PRIORITÀ 2 (fallback visivo ad alta risoluzione): scatta uno screenshot full-res del monitor primario, individua il riquadro esatto dell'elemento descritto tramite vision grounding e lo clicca al centro.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "target": types.Schema(type=types.Type.STRING, description="Descrizione visiva precisa dell'elemento e della sua posizione (es. 'icona ingranaggio Impostazioni in alto a destra')"),
                    "button": types.Schema(type=types.Type.STRING, enum=["left", "right", "middle"]),
                    "clicks": types.Schema(type=types.Type.INTEGER, description="Numero di clic (1..3)"),
                },
                required=["target"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_click",
            description="Esegue clic del mouse alle coordinate normalizzate (0..1000) del monitor primario.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "x": types.Schema(type=types.Type.INTEGER, description="Coordinata X normalizzata (0..1000)"),
                    "y": types.Schema(type=types.Type.INTEGER, description="Coordinata Y normalizzata (0..1000)"),
                    "button": types.Schema(
                        type=types.Type.STRING,
                        description="Pulsante mouse: left, right o middle",
                        enum=["left", "right", "middle"],
                    ),
                    "clicks": types.Schema(type=types.Type.INTEGER, description="Numero di clic (1..3)"),
                },
                required=["x", "y"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_move",
            description="Sposta il cursore del mouse alle coordinate normalizzate (0..1000) senza cliccare.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "x": types.Schema(type=types.Type.INTEGER, description="Coordinata X normalizzata (0..1000)"),
                    "y": types.Schema(type=types.Type.INTEGER, description="Coordinata Y normalizzata (0..1000)"),
                },
                required=["x", "y"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_drag",
            description="Trascina con il pulsante sinistro da (from_x, from_y) a (to_x, to_y) in coordinate normalizzate (0..1000).",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "from_x": types.Schema(type=types.Type.INTEGER),
                    "from_y": types.Schema(type=types.Type.INTEGER),
                    "to_x": types.Schema(type=types.Type.INTEGER),
                    "to_y": types.Schema(type=types.Type.INTEGER),
                    "duration": types.Schema(type=types.Type.NUMBER, description="Durata trascinamento in secondi (0.1..2.0)"),
                },
                required=["from_x", "from_y", "to_x", "to_y"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_type_text",
            description="Inserisce testo (supporta Unicode e accenti italiani via appunti Ctrl+V) nella finestra attiva.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "text": types.Schema(type=types.Type.STRING, description="Testo da inserire"),
                    "press_enter": types.Schema(type=types.Type.BOOLEAN, description="Premere Invio dopo il testo"),
                },
                required=["text"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_press_hotkey",
            description="Preme un tasto o combinazione di tasti (es. ['ctrl','s'], ['alt','tab'], ['enter']).",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "keys": types.Schema(
                        type=types.Type.ARRAY,
                        items=types.Schema(type=types.Type.STRING),
                        description="Lista di 1..4 nomi tasto",
                    ),
                },
                required=["keys"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_scroll",
            description="Scorre la rotellina del mouse (positivo=su, negativo=giù). Opzionalmente sposta prima il cursore.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "clicks": types.Schema(type=types.Type.INTEGER, description="Quantità di scroll (-2000..2000)"),
                    "x": types.Schema(type=types.Type.INTEGER, description="Coordinata X opzionale (0..1000)"),
                    "y": types.Schema(type=types.Type.INTEGER, description="Coordinata Y opzionale (0..1000)"),
                },
                required=["clicks"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_open_app_or_url",
            description="Apre un URL http(s), un'applicazione Windows nota (notepad, calc, explorer, cmd, powershell, wt, code, mspaint, taskmgr) o un percorso locale esistente.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "target": types.Schema(type=types.Type.STRING, description="URL, nome app o percorso"),
                },
                required=["target"],
            ),
        ),
        types.FunctionDeclaration(
            name="antigravity_run_task",
            description="Delega un task complesso (codice, file, terminale, ricerca, automazione web) all'agente Antigravity CLI (agy).",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "prompt": types.Schema(type=types.Type.STRING, description="Istruzione dettagliata per Antigravity"),
                    "workspace": types.Schema(type=types.Type.STRING, description="Cartella di lavoro opzionale"),
                    "continue_conversation": types.Schema(type=types.Type.BOOLEAN, description="Continua l'ultima conversazione agy"),
                    "auto_approve": types.Schema(type=types.Type.BOOLEAN, description="Passa --dangerously-skip-permissions ad agy"),
                },
                required=["prompt"],
            ),
        ),
        types.FunctionDeclaration(
            name="antigravity_status",
            description="Restituisce lo stato corrente del runner Antigravity CLI (disponibilità, task in corso, conversation_id).",
            parameters=types.Schema(type=types.Type.OBJECT, properties={}),
        ),
        types.FunctionDeclaration(
            name="antigravity_cancel_task",
            description="Interrompe immediatamente il task Antigravity attualmente in esecuzione.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={}),
        ),
    ]


def build_live_config(settings: AppSettings) -> types.LiveConnectConfig:
    instruction = SYSTEM_INSTRUCTIONS.get(settings.language, SYSTEM_INSTRUCTIONS["en"])
    return types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=instruction,
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name=settings.gemini_voice or "Kore",
                )
            )
        ),
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        tools=[types.Tool(function_declarations=build_tool_declarations())],
    )


class LiveBridgeSession:
    def __init__(self, websocket: WebSocket, settings: AppSettings) -> None:
        self.websocket = websocket
        self.settings = settings
        self.safety_mode: SafetyMode = settings.safety_mode
        self.agy_runner = AntigravityRunner(default_workspace=settings.agy_workspace)
        self.pending_approvals: dict[str, asyncio.Future[bool]] = {}
        self.active_tool_tasks: dict[str, asyncio.Task[None]] = {}
        self._stopped = False
        self._client_send_lock = asyncio.Lock()
        self._ws_send_lock = asyncio.Lock()
        self._session: Any = None

    async def _ws_send_json(self, payload: dict[str, Any]) -> None:
        async with self._ws_send_lock:
            try:
                await self.websocket.send_text(json.dumps(payload, ensure_ascii=False))
            except Exception:
                pass

    async def _ws_send_audio(self, pcm_bytes: bytes) -> None:
        async with self._ws_send_lock:
            try:
                await self.websocket.send_bytes(bytes([PREFIX_AUDIO]) + pcm_bytes)
            except Exception:
                pass

    def resolve_approval(self, call_id: str, approved: bool) -> bool:
        fut = self.pending_approvals.get(call_id)
        if fut and not fut.done():
            fut.set_result(bool(approved))
            return True
        return False

    def requires_approval(self, tool_name: str) -> bool:
        return self.safety_mode == "confirm" and tool_name in ALL_MUTATING_TOOLS

    async def _request_approval(
        self,
        call_id: str,
        tool_name: str,
        args: dict[str, Any],
        preview_image: str = "",
        resolved: dict[str, Any] | None = None,
    ) -> bool:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[bool] = loop.create_future()
        self.pending_approvals[call_id] = fut
        payload: dict[str, Any] = {
            "type": "approval_request",
            "call_id": call_id,
            "tool": tool_name,
            "args": args,
        }
        if preview_image:
            payload["preview_image"] = preview_image
        if resolved:
            payload["resolved"] = resolved
        await self._ws_send_json(payload)
        try:
            return await asyncio.wait_for(fut, timeout=APPROVAL_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            return False
        finally:
            self.pending_approvals.pop(call_id, None)

    async def _pre_resolve_pointer_tool(
        self,
        name: str,
        args: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """Pre-resolves exact pixel coordinates for click tools before approval.
        Returns (resolved_meta, early_return_result).
        """
        if name == "desktop_click":
            px, py = await asyncio.to_thread(desktop.norm_to_screen, args.get("x", 0), args.get("y", 0))
            nx, ny = await asyncio.to_thread(desktop.screen_to_norm, px, py)
            return {"method": "coords", "label": f"({args.get('x', 0)}, {args.get('y', 0)})", "x_px": px, "y_px": py, "x_norm": nx, "y_norm": ny}, None

        if name == "desktop_click_element":
            found = await asyncio.to_thread(
                desktop.desktop_find_element,
                args.get("name", ""),
                args.get("control_type", ""),
                args.get("scope", "auto"),
            )
            if not found.get("found"):
                return None, {
                    "status": "not_found",
                    "message": f"Nessun elemento UIA trovato per '{args.get('name', '')}'. Prova desktop_locate_and_click.",
                    "suggestions": found.get("suggestions", []),
                }
            el = found["element"]
            return {
                "method": "uia",
                "label": f"{el['name']} [{el['type']}]",
                "element_name": el["name"],
                "element_type": el["type"],
                "x_px": el["x_px"],
                "y_px": el["y_px"],
                "x_norm": el["x_norm"],
                "y_norm": el["y_norm"],
            }, None

        if name == "desktop_locate_and_click":
            located = await asyncio.to_thread(
                grounding.locate_target_on_screen,
                args.get("target", ""),
                self.settings.gemini_api_key,
                self.settings.gemini_grounding_model,
            )
            if not located.get("found"):
                return None, {
                    "status": "not_found",
                    "message": f"Elemento visivo '{args.get('target', '')}' non trovato sullo screenshot full-res.",
                }
            return {
                "method": "vision_grounding",
                "label": located.get("label", args.get("target", "")),
                "box_2d": located.get("box_2d"),
                "confidence": located.get("confidence"),
                "x_px": located["x_px"],
                "y_px": located["y_px"],
                "x_norm": located["x_norm"],
                "y_norm": located["y_norm"],
            }, None

        return None, None

    async def _dispatch_tool(
        self,
        call_id: str,
        name: str,
        args: dict[str, Any],
        resolved: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if name == "desktop_get_info":
            return await asyncio.to_thread(desktop.desktop_get_info)
        if name == "desktop_list_elements":
            return await asyncio.to_thread(
                desktop.desktop_list_elements,
                args.get("filter_text", ""),
                args.get("max_elements", 40),
                args.get("scope", "auto"),
            )
        if name in {"desktop_click", "desktop_click_element", "desktop_locate_and_click"} and resolved:
            click_res = await asyncio.to_thread(
                desktop.desktop_click_px,
                resolved["x_px"],
                resolved["y_px"],
                args.get("button", "left"),
                args.get("clicks", 1),
            )
            return {
                **click_res,
                "method": resolved.get("method"),
                "label": resolved.get("label"),
            }
        if name == "desktop_click":
            return await asyncio.to_thread(
                desktop.desktop_click,
                args.get("x", 0),
                args.get("y", 0),
                args.get("button", "left"),
                args.get("clicks", 1),
            )
        if name == "desktop_click_element":
            return await asyncio.to_thread(
                desktop.desktop_click_element,
                args.get("name", ""),
                args.get("control_type", ""),
                args.get("button", "left"),
                args.get("clicks", 1),
                args.get("scope", "auto"),
            )
        if name == "desktop_move":
            return await asyncio.to_thread(desktop.desktop_move, args.get("x", 0), args.get("y", 0))
        if name == "desktop_drag":
            return await asyncio.to_thread(
                desktop.desktop_drag,
                args.get("from_x", 0),
                args.get("from_y", 0),
                args.get("to_x", 0),
                args.get("to_y", 0),
                args.get("duration", 0.3),
            )
        if name == "desktop_type_text":
            return await asyncio.to_thread(
                desktop.desktop_type_text,
                args.get("text", ""),
                bool(args.get("press_enter", False)),
            )
        if name == "desktop_press_hotkey":
            return await asyncio.to_thread(desktop.desktop_press_hotkey, args.get("keys", []))
        if name == "desktop_scroll":
            return await asyncio.to_thread(
                desktop.desktop_scroll,
                args.get("clicks", 0),
                args.get("x"),
                args.get("y"),
            )
        if name == "desktop_open_app_or_url":
            return await asyncio.to_thread(desktop.desktop_open_app_or_url, args.get("target", ""))
        if name == "antigravity_status":
            return self.agy_runner.status()
        if name == "antigravity_cancel_task":
            return await self.agy_runner.cancel()
        if name == "antigravity_run_task":

            async def _forward_event(event: dict[str, Any]) -> None:
                compact = json.dumps(event, ensure_ascii=False)
                if len(compact) > 600:
                    compact = compact[:600] + "..."
                await self._ws_send_json(
                    {
                        "type": "tool_event",
                        "call_id": call_id,
                        "tool": name,
                        "status": "running",
                        "stream_line": compact,
                    }
                )

            return await self.agy_runner.run_task(
                prompt=args.get("prompt", ""),
                workspace=args.get("workspace"),
                continue_conversation=bool(args.get("continue_conversation", True)),
                auto_approve=bool(args.get("auto_approve", False)),
                on_event=_forward_event,
            )

        raise ValueError(f"Unknown tool '{name}'.")

    async def _send_tool_response(self, session: Any, call_id: str, name: str, result: dict[str, Any]) -> None:
        if session is None or self._stopped:
            return
        async with self._client_send_lock:
            await session.send_tool_response(
                function_responses=[
                    types.FunctionResponse(
                        id=call_id,
                        name=name,
                        response=result,
                    )
                ]
            )

    async def execute_tool_call(self, session: Any, call: Any) -> dict[str, Any]:
        call_id = str(getattr(call, "id", "") or f"call-{time.time_ns()}")
        name = str(getattr(call, "name", "") or "")
        raw_args = getattr(call, "args", None)
        args = dict(raw_args) if isinstance(raw_args, dict) else {}

        t0 = time.perf_counter()

        try:
            resolved, early_result = await self._pre_resolve_pointer_tool(name, args)
            if early_result is not None:
                duration_ms = round((time.perf_counter() - t0) * 1000)
                await self._ws_send_json(
                    {
                        "type": "tool_event",
                        "call_id": call_id,
                        "tool": name,
                        "args": args,
                        "status": "error",
                        "duration_ms": duration_ms,
                        "result": early_result,
                    }
                )
                await self._send_tool_response(session, call_id, name, early_result)
                return early_result

            if self.requires_approval(name):
                preview_image = ""
                if resolved and "x_px" in resolved and "y_px" in resolved:
                    preview_image = await asyncio.to_thread(
                        desktop.capture_target_preview_b64,
                        resolved["x_px"],
                        resolved["y_px"],
                    )
                approved = await self._request_approval(
                    call_id,
                    name,
                    args,
                    preview_image=preview_image,
                    resolved=resolved,
                )
                if not approved:
                    result = {
                        "status": "rejected_by_user",
                        "reason": "L'utente ha rifiutato o lasciato scadere l'approvazione.",
                    }
                    await self._ws_send_json(
                        {
                            "type": "tool_event",
                            "call_id": call_id,
                            "tool": name,
                            "args": args,
                            "status": "rejected",
                            "duration_ms": round((time.perf_counter() - t0) * 1000),
                            "result": result,
                        }
                    )
                    await self._send_tool_response(session, call_id, name, result)
                    return result

            await self._ws_send_json(
                {
                    "type": "tool_event",
                    "call_id": call_id,
                    "tool": name,
                    "args": args,
                    "status": "running",
                }
            )

            result = await self._dispatch_tool(call_id, name, args, resolved=resolved)
            duration_ms = round((time.perf_counter() - t0) * 1000)
            final_status = "error" if result.get("status") == "error" else "completed"
            await self._ws_send_json(
                {
                    "type": "tool_event",
                    "call_id": call_id,
                    "tool": name,
                    "args": args,
                    "status": final_status,
                    "duration_ms": duration_ms,
                    "result": result,
                }
            )
            await self._send_tool_response(session, call_id, name, result)
            return result
        except asyncio.CancelledError:
            result = {"status": "cancelled", "reason": "Operazione annullata."}
            await self._ws_send_json(
                {
                    "type": "tool_event",
                    "call_id": call_id,
                    "tool": name,
                    "args": args,
                    "status": "cancelled",
                    "duration_ms": round((time.perf_counter() - t0) * 1000),
                    "result": result,
                }
            )
            raise
        except Exception as exc:
            result = {"status": "error", "error": str(exc)}
            await self._ws_send_json(
                {
                    "type": "tool_event",
                    "call_id": call_id,
                    "tool": name,
                    "args": args,
                    "status": "error",
                    "duration_ms": round((time.perf_counter() - t0) * 1000),
                    "result": result,
                }
            )
            await self._send_tool_response(session, call_id, name, result)
            return result
        finally:
            self.active_tool_tasks.pop(call_id, None)

    def _spawn_tool_calls(self, session: Any, function_calls: list[Any]) -> None:
        for call in function_calls:
            call_id = str(getattr(call, "id", "") or f"call-{time.time_ns()}")
            task = asyncio.create_task(self.execute_tool_call(session, call))
            self.active_tool_tasks[call_id] = task

    async def emergency_stop(self) -> None:
        self._stopped = True
        for call_id, fut in list(self.pending_approvals.items()):
            if not fut.done():
                fut.set_result(False)
            self.pending_approvals.pop(call_id, None)

        for call_id, task in list(self.active_tool_tasks.items()):
            if not task.done():
                task.cancel()
            self.active_tool_tasks.pop(call_id, None)

        await self.agy_runner.cancel()

    async def _receive_from_gemini(self, session: Any) -> None:
        while not self._stopped:
            async for response in session.receive():
                if self._stopped:
                    return

                server_content = getattr(response, "server_content", None)
                if server_content is not None:
                    if getattr(server_content, "interrupted", False):
                        await self._ws_send_json({"type": "interrupted"})

                    input_tr = getattr(server_content, "input_transcription", None)
                    if input_tr and getattr(input_tr, "text", None):
                        await self._ws_send_json(
                            {"type": "transcript", "role": "user", "text": input_tr.text}
                        )

                    output_tr = getattr(server_content, "output_transcription", None)
                    if output_tr and getattr(output_tr, "text", None):
                        await self._ws_send_json(
                            {"type": "transcript", "role": "model", "text": output_tr.text}
                        )

                    model_turn = getattr(server_content, "model_turn", None)
                    if model_turn and getattr(model_turn, "parts", None):
                        for part in model_turn.parts:
                            inline = getattr(part, "inline_data", None)
                            if inline and getattr(inline, "data", None):
                                await self._ws_send_audio(inline.data)
                            text = getattr(part, "text", None)
                            if text:
                                await self._ws_send_json({"type": "model_text", "text": text})

                    if getattr(server_content, "turn_complete", False):
                        await self._ws_send_json({"type": "turn_complete"})

                tool_call = getattr(response, "tool_call", None)
                if tool_call and getattr(tool_call, "function_calls", None):
                    self._spawn_tool_calls(session, list(tool_call.function_calls))

                cancellation = getattr(response, "tool_call_cancellation", None)
                if cancellation and getattr(cancellation, "ids", None):
                    for cid in cancellation.ids:
                        task = self.active_tool_tasks.pop(str(cid), None)
                        if task and not task.done():
                            task.cancel()
                        fut = self.pending_approvals.pop(str(cid), None)
                        if fut and not fut.done():
                            fut.set_result(False)

    async def _receive_from_browser(self, session: Any) -> None:
        while not self._stopped:
            message = await self.websocket.receive()
            msg_type = message.get("type")
            if msg_type == "websocket.disconnect":
                self._stopped = True
                return

            raw_bytes = message.get("bytes")
            if raw_bytes and len(raw_bytes) > 1:
                prefix = raw_bytes[0]
                payload = raw_bytes[1:]
                if prefix == PREFIX_AUDIO:
                    async with self._client_send_lock:
                        await session.send_realtime_input(
                            audio=types.Blob(data=payload, mime_type="audio/pcm;rate=16000")
                        )
                elif prefix == PREFIX_VIDEO:
                    async with self._client_send_lock:
                        await session.send_realtime_input(
                            video=types.Blob(data=payload, mime_type="image/jpeg")
                        )
                continue

            raw_text = message.get("text")
            if not raw_text:
                continue
            try:
                data = json.loads(raw_text)
            except json.JSONDecodeError:
                continue

            action = data.get("type")
            if action == "text":
                text = str(data.get("text", "")).strip()
                if text:
                    async with self._client_send_lock:
                        await session.send_client_content(
                            turns={"role": "user", "parts": [{"text": text}]},
                            turn_complete=True,
                        )
            elif action == "approval_decision":
                self.resolve_approval(str(data.get("call_id", "")), bool(data.get("approved", False)))
            elif action == "set_safety_mode":
                mode: SafetyMode = "auto" if str(data.get("mode", "")).lower() == "auto" else "confirm"
                self.safety_mode = mode
                await self._ws_send_json({"type": "safety_mode_updated", "mode": mode})
            elif action == "emergency_stop":
                await self.emergency_stop()
                return

    async def run(self) -> None:
        client = genai.Client(
            api_key=self.settings.gemini_api_key,
            http_options={"api_version": "v1beta"},
        )
        config = build_live_config(self.settings)

        try:
            async with client.aio.live.connect(model=self.settings.gemini_live_model, config=config) as session:
                self._session = session
                await self._ws_send_json(
                    {
                        "type": "ready",
                        "model": self.settings.gemini_live_model,
                        "voice": self.settings.gemini_voice,
                        "safety_mode": self.safety_mode,
                    }
                )

                recv_gemini = asyncio.create_task(self._receive_from_gemini(session))
                recv_browser = asyncio.create_task(self._receive_from_browser(session))

                done, pending = await asyncio.wait(
                    {recv_gemini, recv_browser},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                self._stopped = True
                for task in pending:
                    task.cancel()
                for task in done:
                    exc = task.exception()
                    if exc and not isinstance(exc, (WebSocketDisconnect, asyncio.CancelledError)):
                        await self._ws_send_json({"type": "error", "message": str(exc)})
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            await self._ws_send_json({"type": "error", "message": f"Connessione Gemini Live fallita: {exc}"})
        finally:
            await self.emergency_stop()
            self._session = None
