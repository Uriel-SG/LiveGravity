(() => {
  "use strict";

  const THEME_STORAGE_KEY = "livegravity-theme";
  const GRID_STORAGE_KEY = "livegravity-grid";
  const LANG_STORAGE_KEY = "livegravity-lang";
  const PREFIX_AUDIO = 0x01;
  const PREFIX_VIDEO = 0x02;
  const VOICE_STYLES = { Zephyr: ["bright", "brillante"], Puck: ["upbeat", "allegra"], Charon: ["informative", "da annunciatore"], Kore: ["firm", "decisa"], Fenrir: ["excitable", "vivace"], Leda: ["youthful", "giovane"], Orus: ["firm", "decisa"], Aoede: ["breezy", "leggera"], Callirrhoe: ["easy-going", "rilassata"], Autonoe: ["bright", "brillante"], Enceladus: ["breathy", "sussurrata"], Iapetus: ["clear", "chiara"], Umbriel: ["easy-going", "rilassata"], Algieba: ["smooth", "morbida"], Despina: ["smooth", "morbida"], Erinome: ["clear", "chiara"], Algenib: ["gravelly", "roca"], Rasalgethi: ["informative", "da annunciatore"], Laomedeia: ["upbeat", "allegra"], Achernar: ["soft", "delicata"], Alnilam: ["firm", "decisa"], Schedar: ["even", "regolare"], Gacrux: ["mature", "matura"], Pulcherrima: ["forward", "diretta"], Achird: ["friendly", "amichevole"], Zubenelgenubi: ["casual", "informale"], Vindemiatrix: ["gentle", "gentile"], Sadachbia: ["lively", "energica"], Sadaltager: ["knowledgeable", "competente"], Sulafat: ["warm", "calda"] };
  const systemThemeQuery = window.matchMedia("(prefers-color-scheme: dark)");

  const I18N = {
    en: {
      plan_title: "Scheduled",
      plan_hint: "What LiveGravity does by itself at the time you choose. You can also just say it: \"every weekday at 8 send me the day's appointments and the weather in Rome\".",
      plan_what: "What to do",
      plan_report: "Report of the day",
      plan_reminder: "Reminder",
      plan_job: "Job in the background",
      plan_days: "Which days",
      plan_every_day: "Every day",
      plan_weekdays: "Monday to Friday",
      plan_weekend: "Saturday and Sunday",
      plan_first: "The 1st of the month",
      plan_time: "Time",
      plan_deliver: "Where the result goes",
      plan_way_auto: "Where possible",
      plan_way_telegram: "On Telegram",
      plan_way_email: "By e-mail",
      plan_way_both: "Telegram and e-mail",
      plan_way_here: "Here on the PC",
      plan_text: "Details",
      plan_text_report: "Besides the appointments (optional): the weather in Rome, the news about…",
      plan_text_reminder: "What to remind you of",
      plan_text_job: "What to do, with everything that is needed",
      plan_add: "Add",
      plan_empty: "Nothing scheduled yet.",
      plan_next: "Next: {when}",
      plan_paused: "Paused",
      plan_over: "Done",
      plan_last_ok: "Last time ({when}): done.",
      plan_last_bad: "Last time ({when}): {text}",
      plan_doing: "Working on it…",
      plan_run: "Now",
      plan_run_tip: "Do it now, as a test",
      plan_switch: "On or paused",
      plan_added: "Added.",
      plan_started: "Started: the result arrives as usual.",
      plan_stay_tip: "It is done only while LiveGravity is running: switch on Silent mode here below to keep it running with the window closed.",
      plan_err_text: "Write what to do.",
      plan_err_time: "Choose a time.",
      plan_err_same: "The same plan is already there.",
      plan_err_many: "There are too many plans: remove some first.",
      plan_err_telegram: "Telegram is not connected: do it here above, or choose another way.",
      plan_err_email: "Your e-mail is not set: do it here below, or choose another way.",
      cal_title: "Calendar",
      cal_none: "not connected",
      cal_hint: "Reading only. The address stays on this computer. The report is written by the program and not by Gemini, which sees your appointments when you talk with the assistant.",
      cal_step1: "In Google Calendar's settings choose your calendar on the left, then <b>Integrate calendar</b>.",
      cal_step2: "Copy the <b>Secret address in iCal format</b> and paste it here. Outlook, iCloud and others have one too. Whoever has it can read your calendar: do not share it.",
      cal_open_google: "Open Google Calendar",
      cal_ph: "Secret address, https://…/basic.ics",
      cal_reading: "Reading the calendar…",
      cal_ok: "Connected: {name}",
      cal_remove: "Remove",
      cal_err_format: "This is not an iCal address: it begins with https:// and usually ends with .ics.",
      cal_err_not_calendar: "There is no calendar at that address.",
      cal_err_refused: "That address does not open: copy it again, all of it.",
      cal_err_network: "The calendar cannot be reached. Check the connection and try again.",
      cal_err_same: "This calendar is already connected.",
      cal_err_many: "There are already six calendars: remove one first.",
      mail_title: "E-mail",
      mail_none: "not set",
      mail_hint: "To receive the reports by e-mail. LiveGravity writes only to this address, which is yours, and to nobody else.",
      mail_address_ph: "Your address",
      mail_password_ph: "App password",
      mail_server_ph: "Outgoing server, e.g. smtp.gmail.com",
      mail_save: "Try and save",
      mail_google: "With Google you need an app password, not your own: it requires 2-step verification.",
      mail_open_google: "Create it",
      mail_sending: "Sending a test…",
      mail_ok: "It works: a test message is in your mailbox.",
      mail_err_address: "This address is not valid.",
      mail_err_password: "Write the password.",
      mail_err_server: "The outgoing server is missing or not right: your mail provider's help page has it, under SMTP.",
      mail_err_closed: "Microsoft no longer lets programs into Outlook.com and Hotmail with a password: use Telegram, or another mailbox.",
      mail_err_refused: "The mailbox refuses address or password. Google, Yahoo and iCloud want an app password.",
      mail_err_network: "The server cannot be reached. Check the connection and the name of the server.",
      mail_err_rejected: "The server did not accept the message.",
      phone_title: "From your phone, with Telegram",
      phone_hint: "Write or send voice notes to your own bot from anywhere: LiveGravity does it on this PC and answers there. It asks for a yes with buttons, and listens to nobody else.",
      phone_step1: "On Telegram open <b>@BotFather</b>, send <code>/newbot</code> and choose a name.",
      phone_step2: "Paste here the key it gives you. It stays on this computer.",
      phone_open_father: "Open BotFather",
      phone_key_ph: "Key of your bot",
      phone_connect: "Connect",
      phone_pair: "Now show that the chat is yours: open the bot and press Start, or send it this code.",
      phone_open: "Open @{bot}",
      phone_new_code: "New code",
      phone_test: "Send a test",
      phone_forget: "Disconnect",
      phone_state_off: "",
      phone_state_starting: "Connecting…",
      phone_state_pairing: "Waiting for the code in the chat…",
      phone_state_expired: "The code has expired.",
      phone_state_connected: "Connected to @{bot}. Send it a message.",
      phone_state_refused: "Telegram no longer accepts this key. Disconnect, then paste a new one.",
      phone_state_conflict: "Another program is using this bot: create one only for LiveGravity.",
      phone_state_offline: "Telegram cannot be reached. I keep trying.",
      phone_err_format: "This does not look like the key of a bot: it is made of numbers, a colon and letters.",
      phone_err_refused: "Telegram does not recognise this key. Copy it again from BotFather.",
      phone_err_network: "Telegram cannot be reached. Check the connection and try again.",
      phone_tested: "Sent: look at your phone.",
      phone_not_tested: "It could not be sent.",
      phone_stay_tip: "To be reachable with the window closed, also switch on Silent mode here below.",
      stay_title: "Silent mode",
      stay_silent: "Stay active when I close the window",
      stay_silent_hint: "An icon remains near the clock: jobs, reminders and Telegram keep working. The microphone is off until you open the window again. To close completely: right click on the icon, Quit.",
      stay_autostart: "Start with Windows, without opening the window",
      stay_awake: "Keep the PC awake while it is plugged in",
      stay_awake_hint: "A sleeping PC receives nothing. The screen can still go off. With the PC locked, jobs, files and searches work; mouse and screen do not.",
      stay_source: "Available in the installed program.",
      work_title: "Jobs in the background",
      work_hint: "Installing, configuring, programming, servers: LiveGravity does them by itself, without the screen, while you go on with something else.",
      work_always: "Always use Antigravity",
      work_always_hint: "For those who have a Google AI plan. When it is off, jobs are done by Gemini Flash with your key, and Antigravity is called only for the hardest ones. When its quota ends, Flash goes on.",
      work_model: "Antigravity model",
      work_effort: "Effort",
      work_model_auto: "Model: Antigravity decides",
      work_effort_auto: "Effort: automatic",
      work_effort_low: "Low",
      work_effort_medium: "Medium",
      work_effort_high: "High",
      work_effort_xhigh: "Extra high",
      agy_missing: "Antigravity is not installed.",
      agy_signin: "Antigravity is installed, but not signed in.",
      agy_ready: "Antigravity is ready.",
      agy_quota: "{name}: {n}% of the quota left, renewed on {when}.",
      agy_checking: "Asking Antigravity...",
      agy_install: "Install Antigravity",
      agy_login: "Sign in",
      agy_installing: "Installing Antigravity: it takes a minute or two...",
      agy_signing_in: "Sign in with Google in the page that has opened in your browser.",
      agy_error_install: "Antigravity was not installed. Try again, or install it from antigravity.google.",
      agy_error_login: "Antigravity is installed, but the sign-in was not completed. Try again.",
      agy_done: "Antigravity is installed and ready.",
      servers_title: "Servers (SSH)",
      servers_hint: "Say \"on the server…\" with the name you give here. Gemini learns only the name: address and key stay on this computer. Password sign-in is not supported.",
      server_add: "Add a server",
      server_test: "Test",
      server_remove: "Remove",
      server_name: "Name, e.g. website",
      server_host: "Address",
      server_user: "User",
      server_port: "Port",
      server_key: "Path of the private key file",
      server_testing: "Connecting...",
      server_ok: "It works. {detail}",
      server_fail_refused_key: "The server refuses the key: check user and file. A key with a passphrase works only if ssh-agent has it.",
      server_fail_changed: "Careful: the server's identity is not the one of last time. If you have not reinstalled it, do not go on.",
      server_fail_unknown_host: "That address does not exist.",
      server_fail_silent: "The server does not answer: it may be off, or the port may be closed.",
      server_fail_open_key: "ssh refuses the key file, because other users of this computer can read it.",
      server_fail_bad_key: "That file is not a private key in OpenSSH format. PuTTY's .ppk files must be converted.",
      server_err_name: "Give every server a name of letters and numbers.",
      server_err_host: "The address of a server is not valid.",
      server_err_user: "The user of a server is not valid.",
      server_err_port: "The port must be a number from 1 to 65535.",
      server_err_key: "The key file does not exist: write its whole path.",
      server_err_key_public: "That is the public key: choose the file without .pub.",
      server_err_key_content: "Write the path of the key file, not its content.",
      server_err_twice: "Two servers have the same name.",
      job_ended_done: "Job finished: {task}",
      job_ended_failed: "The job was not completed: {task}",
      job_question: "A job is asking: {question}",
      welcome_agy: "Install <strong>Antigravity</strong> too (optional): Google's assistant for programming, useful for big projects and if you have a Google AI plan. After this window it asks you to sign in.",
      welcome_title: "Welcome to LiveGravity",
      welcome_skip: "Later",
      welcome_lead: "Only one thing is missing: a Gemini key. It is free and takes a minute. Everything else is already set.",
      welcome_step1: "Open Google AI Studio and sign in with your Google account.",
      welcome_open: "Open AI Studio",
      welcome_step2: "Press <strong>Create API key</strong>, then <strong>copy</strong> the key shown.",
      welcome_step3: "Paste it here:",
      welcome_privacy: "The key stays on this PC, in LiveGravity's settings file, and is sent only to Google. The free plan has daily limits: when a model runs out, another takes over by itself.",
      welcome_save: "Check and continue",
      welcome_checking: "Checking...",
      welcome_err_format: "This does not look like a key: copy the whole of it, without spaces.",
      welcome_err_refused: "Google does not accept this key. Check that you copied all of it, or create a new one.",
      welcome_err_network: "Google cannot be reached: check the internet connection and try again.",
      welcome_ok: "The key works. You are ready.",
      welcome_use: "Press <strong>Start assistant</strong>, allow the microphone, and speak. For example: <em>open Notepad and write the shopping list</em>.",
      welcome_ext: "Optional, for Gmail, WhatsApp Web and other sites: in Chrome open <strong>chrome://extensions</strong>, turn on <strong>Developer mode</strong>, press <strong>Load unpacked</strong> and choose this folder:",
      welcome_ext_btn: "Show the folder",
      welcome_close: "Close",
      start_all: "Start assistant",
      stop_all: "Stop",
      start_all_tip: "Connects the voice, turns on the microphone and shows your screen to the assistant, in one click",
      listen: "Listen",
      voice_hint: "The new voice is used from the next connection. Samples are indicative.",
      lbl_speed: "Speaking speed",
      lbl_memory: "What the assistant remembers about you",
      memory_ph: "One note per line, for example: I use Outlook for work mail",
      memory_hint: "It adds notes when you say \"remember that...\". Edit or delete them here.",
      open_logs: "Open log folder",
      model_auto: "Automatic (recommended)",
      key_help: 'Free key in one minute: open <a href="https://aistudio.google.com/apikey" target="_blank" rel="noopener">aistudio.google.com/apikey</a>, sign in with Google, press "Create API key", copy it here.',
      toast_reminder: "Reminder: {text}",
      update_now: "Update",
      update_news: "What's new",
      update_later: "Later",
      update_check: "Check for updates",
      update_found: "LiveGravity {v} is available. It closes, updates and reopens by itself in about a minute.",
      update_found_source: "LiveGravity {v} is available. This copy runs from the source: update it with git pull.",
      update_downloading: "Downloading LiveGravity {v}...",
      update_installing: "Installing LiveGravity {v}: the program closes now and reopens by itself.",
      update_none: "You have the latest version ({v}).",
      update_unreachable: "Could not check for updates: is the Internet connection working?",
      update_failed_download: "The download was interrupted. Nothing has changed: try again.",
      update_failed_fingerprint: "The downloaded file is not the one published, so it was thrown away. Nothing has changed.",
      update_failed_other: "The update did not start. Nothing has changed: you can download it from the releases page.",
      update_done: "Updated to version {v}.",
      update_not_done: "The update to {v} was not completed. Try again, or download it from the releases page.",
      toast_ext_old: "The Chrome extension is an old version: open chrome://extensions and press the reload arrow on LiveGravity.",
      toast_not_monitor: "You are sharing a single window or tab. Share the entire screen for precise clicks.",
      sys_resumed: "Connection renewed, same conversation.",
      toast_model_switched: "Gemini quota exhausted for {from}: continuing with {to}.",
      safety_mode_tip: "Action safety mode",
      safety_confirm: "Confirm",
      safety_smart: "Smart",
      safety_auto: "Auto",
      launch_cdp: "Chrome CDP",
      launch_cdp_tip: "Launch Chrome/Edge with DOM CDP port 9222 for 99.9% Web/ERP precision",
      opt_smart: "Smart (auto-run forms/scroll, confirm Save/Delete/Shell)",
      toast_cdp_launched: "Chrome/Edge launched with CDP debugging on port {port}.",
      lang_tip: "Interface & voice language",
      theme_tip: "Interface theme",
      theme_system: "System",
      theme_light: "Light",
      theme_dark: "Dark",
      settings: "Settings",
      install_app: "Install App",
      skills_btn: "Skills",
      skills_modal_title: "Skills & Learning Mode (SKILL.md)",
      rec_goal_ph: "What are you teaching? (e.g. Export weekly report)",
      rec_start: "Learn by Watching",
      rec_stop: "Stop & Generate Skill",
      skills_saved: "Saved Skills",
      skill_new: "+ New",
      skill_name_ph: "Skill name",
      skill_desc_ph: "Short 1-line description (when to use this skill)",
      skill_body_ph: "# Procedure\n1. Step one...\n2. Verify result...",
      skill_delete: "Delete",
      skill_save_btn: "Save SKILL.md",
      skills_empty: "No skills yet. Record one or click + New.",
      toast_rec_started: "Recording started — perform the task on Windows, then click Stop & Generate.",
      toast_rec_saved: "Skill learned and saved: {name}",
      toast_skill_saved: "Skill saved: {name}",
      toast_skill_deleted: "Skill deleted.",
      end_session: "End Session",
      end_session_tip: "Disconnect Live, stop screen share and mic",
      emergency_stop: "Emergency Stop",
      emergency_stop_tip: "Stop everything at once, background jobs included (Shift+Esc)",
      panel_vision: "Live Vision & Voice",
      viewport_empty: "No active screen share.<br />Press <strong>Start assistant</strong>: voice, microphone and screen in one click.",
      viewport_note: "The assistant sees the main screen only while sharing is on. Stop Screen hides it at any time.",
      connect_live: "Connect Live",
      disconnect: "Disconnect",
      cancel: "Cancel",
      share_screen: "Share Screen",
      stop_screen: "Stop Screen",
      send_frame: "Send Frame",
      mic_on: "Mic ON",
      mic_lent: "Mic paused",
      mic_off: "Mic OFF",
      mic_level: "Microphone level",
      grid_on: "Grid 0-1000 ON",
      grid_off: "Grid 0-1000 OFF",
      grid_tip: "Overlay 0-1000 coordinate grid on outgoing frames",
      panel_transcript: "Transcript & Instructions",
      clear: "Clear",
      text_placeholder: "Send a silent text instruction to LiveGravity...",
      send: "Send",
      approval_title: "Action Approval Required",
      approve_btn: "Approve [Enter]",
      reject_btn: "Reject [Esc]",
      queue_more: "+{n} queued",
      panel_actions: "Desktop & Antigravity Actions",
      test_dpi: "DPI Check",
      col_time: "Time",
      col_tool: "Tool",
      col_params: "Parameters",
      col_status: "Status",
      col_duration: "Duration",
      table_empty: "No actions executed in this session.",
      detail_title: "Details / Live Antigravity Output",
      detail_empty: "Select a row to inspect parameters, results, or live Antigravity NDJSON output.",
      log_cleared: "Log cleared.",
      modal_title: "LiveGravity Settings (.env)",
      key_placeholder: "Paste new key (leave blank to keep current)",
      show: "Show",
      hide: "Hide",
      key_configured: "Key status: configured ({masked})",
      key_missing: "Key status: missing — paste it here or in .env",
      lbl_model: "Gemini Live Model",
      check_models: "Check API Models",
      model_hint: "Leave it empty: the best model is chosen by itself, and another takes over when its quota ends. Use \"Check API Models\" to list Live models enabled on your key.",
      lbl_voice: "Preset Voice",
      lbl_workspace: "Folder where jobs work (optional)",
      workspace_placeholder: "e.g. C:\\Users\\you\\Projects\\MyApp",
      lbl_safety: "Default Safety Mode",
      opt_confirm: "Confirm every action",
      opt_auto: "Automatic (execute immediately without confirmation)",
      save_env: "Save to .env",
      role_user: "YOU",
      role_model: "LIVE",
      role_sys: "SYS",
      toast_status_err: "Status load error: {msg}",
      toast_screen_started: "Screen sharing started.",
      toast_screen_err: "Screen share cancelled/error: {msg}",
      toast_mic_on: "Microphone active (16kHz PCM + AEC).",
      toast_mic_err: "Microphone error: {msg}",
      toast_key_needed: "Configure GEMINI_API_KEY before connecting.",
      toast_live_ok: "Connected to Gemini Live.",
      toast_ws_err: "WebSocket connection error.",
      toast_session_ended: "Session ended.",
      toast_emergency: "EMERGENCY STOP executed ({n} sessions stopped).",
      toast_emergency_err: "Emergency stop error: {msg}",
      toast_safety_set: "Safety mode set to {mode}.",
      toast_safety_err: "Safety update error: {msg}",
      toast_dpi_ok: "Monitor detected: {w}x{h}",
      toast_dpi_err: "DPI check failed: {msg}",
      toast_models_ok: "Found {n} compatible Live models.",
      toast_models_err: "Model check failed: {msg}",
      toast_saved: "Configuration saved to .env.",
      toast_save_err: "Save error: {msg}",
      toast_lang_set: "Language switched to English. Reconnect Live to apply to voice.",
      sys_ws_open: "WebSocket open, connecting to Gemini Live...",
      sys_live_ready: "Live session active ({model} / {voice}).",
      sys_interrupted: "[Interrupted by user]",
      sys_closed: "Session closed (code {code}).",
      sys_error: "ERROR: {msg}",
    },
    it: {
      plan_title: "Pianificazioni",
      plan_hint: "Ciò che LiveGravity fa da solo all'ora che scegli. Puoi anche solo dirlo: «dal lunedì al venerdì alle 8 mandami gli impegni del giorno e il meteo di Roma».",
      plan_what: "Che cosa fare",
      plan_report: "Resoconto del giorno",
      plan_reminder: "Promemoria",
      plan_job: "Lavoro in background",
      plan_days: "In quali giorni",
      plan_every_day: "Ogni giorno",
      plan_weekdays: "Dal lunedì al venerdì",
      plan_weekend: "Sabato e domenica",
      plan_first: "Il primo del mese",
      plan_time: "Ora",
      plan_deliver: "Dove arriva il risultato",
      plan_way_auto: "Dove è possibile",
      plan_way_telegram: "Su Telegram",
      plan_way_email: "Per e-mail",
      plan_way_both: "Telegram ed e-mail",
      plan_way_here: "Qui sul PC",
      plan_text: "Dettagli",
      plan_text_report: "Oltre agli impegni (facoltativo): il meteo di Roma, le notizie su…",
      plan_text_reminder: "Che cosa ricordarti",
      plan_text_job: "Che cosa fare, con tutto ciò che serve",
      plan_add: "Aggiungi",
      plan_empty: "Ancora niente di pianificato.",
      plan_next: "Prossima volta: {when}",
      plan_paused: "In pausa",
      plan_over: "Fatto",
      plan_last_ok: "Ultima volta ({when}): fatto.",
      plan_last_bad: "Ultima volta ({when}): {text}",
      plan_doing: "Ci sto lavorando…",
      plan_run: "Ora",
      plan_run_tip: "Fallo adesso, per prova",
      plan_switch: "Attivo o in pausa",
      plan_added: "Aggiunto.",
      plan_started: "Avviato: il risultato arriva come al solito.",
      plan_stay_tip: "Viene fatto solo mentre LiveGravity è attivo: accendi la Modalità silenziosa qui sotto per tenerlo attivo a finestra chiusa.",
      plan_err_text: "Scrivi che cosa fare.",
      plan_err_time: "Scegli un'ora.",
      plan_err_same: "La stessa pianificazione c'è già.",
      plan_err_many: "Le pianificazioni sono troppe: prima togline qualcuna.",
      plan_err_telegram: "Telegram non è collegato: collegalo qui sopra, o scegli un'altra strada.",
      plan_err_email: "La tua e-mail non è impostata: aggiungila qui sotto, o scegli un'altra strada.",
      cal_title: "Calendario",
      cal_none: "non collegato",
      cal_hint: "Sola lettura. L'indirizzo resta su questo computer. Il resoconto lo scrive il programma e non Gemini, che vede i tuoi impegni quando parli con l'assistente.",
      cal_step1: "Nelle impostazioni di Google Calendar scegli a sinistra il tuo calendario, poi <b>Integra calendario</b>.",
      cal_step2: "Copia l'<b>Indirizzo segreto in formato iCal</b> e incollalo qui. Ce l'hanno anche Outlook, iCloud e altri. Chi lo possiede può leggere il tuo calendario: non darlo a nessuno.",
      cal_open_google: "Apri Google Calendar",
      cal_ph: "Indirizzo segreto, https://…/basic.ics",
      cal_reading: "Leggo il calendario…",
      cal_ok: "Collegato: {name}",
      cal_remove: "Togli",
      cal_err_format: "Non è un indirizzo iCal: comincia con https:// e di solito finisce con .ics.",
      cal_err_not_calendar: "A quell'indirizzo non c'è un calendario.",
      cal_err_refused: "Quell'indirizzo non si apre: ricopialo per intero.",
      cal_err_network: "Il calendario non è raggiungibile. Controlla la connessione e riprova.",
      cal_err_same: "Questo calendario è già collegato.",
      cal_err_many: "I calendari sono già sei: prima togline uno.",
      mail_title: "E-mail",
      mail_none: "non impostata",
      mail_hint: "Per ricevere i resoconti per e-mail. LiveGravity scrive solo a questo indirizzo, che è il tuo, e a nessun altro.",
      mail_address_ph: "Il tuo indirizzo",
      mail_password_ph: "Password per le app",
      mail_server_ph: "Server di uscita, es. smtp.gmail.com",
      mail_save: "Prova e salva",
      mail_google: "Con Google serve una password per le app, non la tua: richiede la verifica in due passaggi.",
      mail_open_google: "Creala",
      mail_sending: "Mando una prova…",
      mail_ok: "Funziona: nella tua casella c'è un messaggio di prova.",
      mail_err_address: "Questo indirizzo non è valido.",
      mail_err_password: "Scrivi la password.",
      mail_err_server: "Il server di uscita manca o non è giusto: lo trovi nella guida del tuo gestore di posta, alla voce SMTP.",
      mail_err_closed: "Microsoft non lascia più entrare i programmi in Outlook.com e Hotmail con una password: usa Telegram, o un'altra casella.",
      mail_err_refused: "La casella rifiuta indirizzo o password. Google, Yahoo e iCloud vogliono una password per le app.",
      mail_err_network: "Il server non è raggiungibile. Controlla la connessione e il nome del server.",
      mail_err_rejected: "Il server non ha accettato il messaggio.",
      phone_title: "Dal telefono, con Telegram",
      phone_hint: "Scrivi o manda vocali al tuo bot, ovunque tu sia: LiveGravity lo fa su questo PC e ti risponde lì. Chiede un sì con i pulsanti e non ascolta nessun altro.",
      phone_step1: "Su Telegram apri <b>@BotFather</b>, invia <code>/newbot</code> e scegli un nome.",
      phone_step2: "Incolla qui la chiave che ti dà. Resta su questo computer.",
      phone_open_father: "Apri BotFather",
      phone_key_ph: "Chiave del tuo bot",
      phone_connect: "Collega",
      phone_pair: "Ora dimostra che la chat è tua: apri il bot e premi Avvia, oppure scrivigli questo codice.",
      phone_open: "Apri @{bot}",
      phone_new_code: "Nuovo codice",
      phone_test: "Manda una prova",
      phone_forget: "Scollega",
      phone_state_off: "",
      phone_state_starting: "Mi collego…",
      phone_state_pairing: "Aspetto il codice nella chat…",
      phone_state_expired: "Il codice è scaduto.",
      phone_state_connected: "Collegato a @{bot}. Mandagli un messaggio.",
      phone_state_refused: "Telegram non accetta più questa chiave. Scollega e incollane una nuova.",
      phone_state_conflict: "Un altro programma sta usando questo bot: creane uno solo per LiveGravity.",
      phone_state_offline: "Telegram non è raggiungibile. Continuo a provare.",
      phone_err_format: "Non sembra la chiave di un bot: è fatta di numeri, due punti e lettere.",
      phone_err_refused: "Telegram non riconosce questa chiave. Copiala di nuovo da BotFather.",
      phone_err_network: "Telegram non è raggiungibile. Controlla la connessione e riprova.",
      phone_tested: "Inviato: guarda il telefono.",
      phone_not_tested: "Non è stato possibile inviarlo.",
      phone_stay_tip: "Per essere raggiungibile a finestra chiusa, attiva anche la Modalità silenziosa qui sotto.",
      stay_title: "Modalità silenziosa",
      stay_silent: "Resta attivo quando chiudo la finestra",
      stay_silent_hint: "Rimane un'icona vicino all'orologio: lavori, promemoria e Telegram continuano. Il microfono è spento finché non riapri la finestra. Per chiudere del tutto: tasto destro sull'icona, Esci.",
      stay_autostart: "Avvia insieme a Windows, senza aprire la finestra",
      stay_awake: "Tieni sveglio il PC quando è collegato alla corrente",
      stay_awake_hint: "Un PC in sospensione non riceve nulla. Lo schermo può comunque spegnersi. Con il PC bloccato funzionano lavori, file e ricerche; mouse e schermo no.",
      stay_source: "Disponibile nel programma installato.",
      work_title: "Lavori in background",
      work_hint: "Installare, configurare, programmare, server: LiveGravity li fa da solo, senza schermo, mentre tu continui con altro.",
      work_always: "Usa sempre Antigravity",
      work_always_hint: "Per chi ha un piano Google AI. Se è spento, i lavori li fa Gemini Flash con la tua chiave e Antigravity viene chiamato solo per i più difficili. Quando la sua quota finisce, continua Flash.",
      work_model: "Modello di Antigravity",
      work_effort: "Effort",
      work_model_auto: "Modello: decide Antigravity",
      work_effort_auto: "Effort: automatico",
      work_effort_low: "Basso",
      work_effort_medium: "Medio",
      work_effort_high: "Alto",
      work_effort_xhigh: "Molto alto",
      agy_missing: "Antigravity non è installato.",
      agy_signin: "Antigravity è installato, ma manca l'accesso.",
      agy_ready: "Antigravity è pronto.",
      agy_quota: "{name}: resta il {n}% della quota, si rinnova {when}.",
      agy_checking: "Chiedo ad Antigravity...",
      agy_install: "Installa Antigravity",
      agy_login: "Accedi",
      agy_installing: "Installo Antigravity: serve un minuto o due...",
      agy_signing_in: "Accedi con Google nella pagina che si è aperta nel browser.",
      agy_error_install: "Antigravity non è stato installato. Riprova, oppure installalo da antigravity.google.",
      agy_error_login: "Antigravity è installato, ma l'accesso non è stato completato. Riprova.",
      agy_done: "Antigravity è installato e pronto.",
      servers_title: "Server (SSH)",
      servers_hint: "Di' «sul server…» con il nome che dai qui. Gemini conosce solo il nome: indirizzo e chiave restano su questo computer. L'accesso con password non è supportato.",
      server_add: "Aggiungi un server",
      server_test: "Prova",
      server_remove: "Togli",
      server_name: "Nome, es. sito",
      server_host: "Indirizzo",
      server_user: "Utente",
      server_port: "Porta",
      server_key: "Percorso del file della chiave privata",
      server_testing: "Mi collego...",
      server_ok: "Funziona. {detail}",
      server_fail_refused_key: "Il server rifiuta la chiave: controlla utente e file. Una chiave protetta da frase segreta funziona solo se è in ssh-agent.",
      server_fail_changed: "Attenzione: l'identità del server non è quella dell'ultima volta. Se non l'hai reinstallato, non proseguire.",
      server_fail_unknown_host: "Questo indirizzo non esiste.",
      server_fail_silent: "Il server non risponde: può essere spento, oppure la porta è chiusa.",
      server_fail_open_key: "ssh rifiuta il file della chiave, perché possono leggerlo altri utenti di questo computer.",
      server_fail_bad_key: "Quel file non è una chiave privata in formato OpenSSH. I file .ppk di PuTTY vanno convertiti.",
      server_err_name: "Dai a ogni server un nome di lettere e numeri.",
      server_err_host: "L'indirizzo di un server non è valido.",
      server_err_user: "L'utente di un server non è valido.",
      server_err_port: "La porta deve essere un numero da 1 a 65535.",
      server_err_key: "Il file della chiave non esiste: scrivi il percorso completo.",
      server_err_key_public: "Quella è la chiave pubblica: scegli il file senza .pub.",
      server_err_key_content: "Scrivi il percorso del file della chiave, non il suo contenuto.",
      server_err_twice: "Due server hanno lo stesso nome.",
      job_ended_done: "Lavoro finito: {task}",
      job_ended_failed: "Lavoro non completato: {task}",
      job_question: "Un lavoro chiede: {question}",
      welcome_agy: "Installa anche <strong>Antigravity</strong> (facoltativo): l'assistente di Google per programmare, utile per progetti grandi e se hai un piano Google AI. Chiusa questa finestra ti chiederà l'accesso.",
      welcome_title: "Benvenuto in LiveGravity",
      welcome_skip: "Più tardi",
      welcome_lead: "Manca solo una cosa: una chiave di Gemini. È gratuita e serve un minuto. Tutto il resto è già pronto.",
      welcome_step1: "Apri Google AI Studio e accedi con il tuo account Google.",
      welcome_open: "Apri AI Studio",
      welcome_step2: "Premi <strong>Crea chiave API</strong> (Create API key), poi <strong>copia</strong> la chiave mostrata.",
      welcome_step3: "Incollala qui:",
      welcome_privacy: "La chiave resta su questo PC, nel file di impostazioni di LiveGravity, e viene inviata solo a Google. Il piano gratuito ha limiti giornalieri: quando un modello li finisce, ne subentra da solo un altro.",
      welcome_save: "Verifica e continua",
      welcome_checking: "Verifico...",
      welcome_err_format: "Non sembra una chiave: copiala per intero, senza spazi.",
      welcome_err_refused: "Google non accetta questa chiave. Controlla di averla copiata tutta, oppure creane una nuova.",
      welcome_err_network: "Google non è raggiungibile: controlla la connessione e riprova.",
      welcome_ok: "La chiave funziona. È tutto pronto.",
      welcome_use: "Premi <strong>Avvia assistente</strong>, consenti il microfono e parla. Per esempio: <em>apri il blocco note e scrivi la lista della spesa</em>.",
      welcome_ext: "Facoltativo, per Gmail, WhatsApp Web e altri siti: in Chrome apri <strong>chrome://extensions</strong>, attiva <strong>Modalità sviluppatore</strong>, premi <strong>Carica estensione non pacchettizzata</strong> e scegli questa cartella:",
      welcome_ext_btn: "Mostra la cartella",
      welcome_close: "Chiudi",
      start_all: "Avvia assistente",
      stop_all: "Ferma",
      start_all_tip: "Collega la voce, accende il microfono e mostra lo schermo all'assistente, con un solo clic",
      listen: "Ascolta",
      voice_hint: "La nuova voce si usa dal prossimo collegamento. I campioni sono indicativi.",
      lbl_speed: "Velocità di parlata",
      lbl_memory: "Cosa ricorda di te",
      memory_ph: "Una nota per riga, per esempio: per la posta di lavoro uso Outlook",
      memory_hint: "Aggiunge note quando dici «ricordati che...». Qui puoi modificarle o cancellarle.",
      open_logs: "Apri cartella registro",
      model_auto: "Automatico (consigliato)",
      key_help: 'Chiave gratuita in un minuto: apri <a href="https://aistudio.google.com/apikey" target="_blank" rel="noopener">aistudio.google.com/apikey</a>, accedi con Google, premi «Crea chiave API» e copiala qui.',
      toast_reminder: "Promemoria: {text}",
      update_now: "Aggiorna",
      update_news: "Novità",
      update_later: "Più tardi",
      update_check: "Cerca aggiornamenti",
      update_found: "È disponibile LiveGravity {v}. Si chiude, si aggiorna e si riapre da solo in circa un minuto.",
      update_found_source: "È disponibile LiveGravity {v}. Questa copia parte dal codice sorgente: aggiornala con git pull.",
      update_downloading: "Scarico LiveGravity {v}...",
      update_installing: "Installo LiveGravity {v}: ora il programma si chiude e si riapre da solo.",
      update_none: "Hai già l'ultima versione ({v}).",
      update_unreachable: "Non riesco a cercare aggiornamenti: la connessione a Internet funziona?",
      update_failed_download: "Il download si è interrotto. Non è cambiato nulla: riprova.",
      update_failed_fingerprint: "Il file scaricato non è quello pubblicato, quindi è stato eliminato. Non è cambiato nulla.",
      update_failed_other: "L'aggiornamento non è partito. Non è cambiato nulla: puoi scaricarlo dalla pagina delle release.",
      update_done: "Aggiornato alla versione {v}.",
      update_not_done: "L'aggiornamento alla {v} non è stato completato. Riprova, o scaricalo dalla pagina delle release.",
      toast_ext_old: "L'estensione di Chrome è una versione vecchia: apri chrome://extensions e premi la freccia di aggiornamento su LiveGravity.",
      toast_not_monitor: "Stai condividendo una sola finestra o scheda. Condividi lo schermo intero per clic precisi.",
      sys_resumed: "Connessione rinnovata, stessa conversazione.",
      toast_model_switched: "Quota Gemini esaurita per {from}: continuo con {to}.",
      safety_mode_tip: "Modalità di sicurezza azioni",
      safety_confirm: "Conferma",
      safety_smart: "Smart",
      safety_auto: "Auto",
      launch_cdp: "Chrome CDP",
      launch_cdp_tip: "Avvia Chrome/Edge con porta DOM CDP 9222 per precisione 99.9% su Web/ERP",
      opt_smart: "Smart (auto su campi/scroll, conferma su Salva/Elimina/Shell)",
      toast_cdp_launched: "Chrome/Edge avviato con debug CDP sulla porta {port}.",
      lang_tip: "Lingua interfaccia e voce",
      theme_tip: "Tema interfaccia",
      theme_system: "Sistema",
      theme_light: "Light",
      theme_dark: "Dark",
      settings: "Impostazioni",
      install_app: "Installa App",
      skills_btn: "Skill",
      skills_modal_title: "Skill & Modalità Apprendimento (SKILL.md)",
      rec_goal_ph: "Cosa vuoi insegnare? (es. Esporta report settimanale)",
      rec_start: "Impara Guardandomi",
      rec_stop: "Stop & Genera Skill",
      skills_saved: "Skill Salvate",
      skill_new: "+ Nuova",
      skill_name_ph: "Nome skill",
      skill_desc_ph: "Breve descrizione su 1 riga (quando usarla)",
      skill_body_ph: "# Procedura\n1. Primo passo...\n2. Verifica esito...",
      skill_delete: "Elimina",
      skill_save_btn: "Salva SKILL.md",
      skills_empty: "Nessuna skill salvata. Registrala o premi + Nuova.",
      toast_rec_started: "Registrazione avviata — esegui l'attività su Windows, poi premi Stop & Genera.",
      toast_rec_saved: "Skill appresa e salvata: {name}",
      toast_skill_saved: "Skill salvata: {name}",
      toast_skill_deleted: "Skill eliminata.",
      end_session: "Termina Sessione",
      end_session_tip: "Disconnette Live, spegne schermo e microfono",
      emergency_stop: "Stop Emergenza",
      emergency_stop_tip: "Ferma subito tutto, compresi i lavori in background (Shift+Esc)",
      panel_vision: "Visione & Voce Live",
      viewport_empty: "Nessuna condivisione attiva.<br />Premi <strong>Avvia assistente</strong>: voce, microfono e schermo con un clic.",
      viewport_note: "L'assistente vede lo schermo principale solo mentre è acceso. Con «Stop Schermo» lo nascondi quando vuoi.",
      connect_live: "Connetti Live",
      disconnect: "Disconnetti",
      cancel: "Annulla",
      share_screen: "Condividi Schermo",
      stop_screen: "Stop Schermo",
      send_frame: "Invia Frame",
      mic_on: "Mic ON",
      mic_lent: "Mic in pausa",
      mic_off: "Mic OFF",
      mic_level: "Livello microfono",
      grid_on: "Griglia 0-1000 ON",
      grid_off: "Griglia 0-1000 OFF",
      grid_tip: "Sovrappone griglia coordinate 0-1000 sui frame inviati",
      panel_transcript: "Trascrizione & Istruzioni",
      clear: "Pulisci",
      text_placeholder: "Scrivi un'istruzione silenziosa a LiveGravity...",
      send: "Invia",
      approval_title: "Richiesta Approvazione Azione",
      approve_btn: "Approva [Enter]",
      reject_btn: "Rifiuta [Esc]",
      queue_more: "+{n} in coda",
      panel_actions: "Azioni Desktop & Antigravity",
      test_dpi: "Test DPI",
      col_time: "Ora",
      col_tool: "Tool",
      col_params: "Parametri",
      col_status: "Stato",
      col_duration: "Durata",
      table_empty: "Nessuna azione eseguita in questa sessione.",
      detail_title: "Dettaglio / Output Live Antigravity",
      detail_empty: "Seleziona una riga per ispezionare parametri, esito o stream NDJSON di Antigravity.",
      log_cleared: "Log svuotato.",
      modal_title: "Impostazioni LiveGravity (.env)",
      key_placeholder: "Incolla nuova chiave (lascia vuoto per mantenere)",
      show: "Mostra",
      hide: "Nascondi",
      key_configured: "Stato chiave: configurata ({masked})",
      key_missing: "Stato chiave: mancante — inseriscila qui o in .env",
      lbl_model: "Modello Gemini Live",
      check_models: "Verifica Modelli API",
      model_hint: "Lascialo vuoto: il modello migliore viene scelto da solo e, se finisce la quota, continua un altro. Usa \"Verifica Modelli API\" per leggere i modelli Live abilitati sulla tua chiave.",
      lbl_voice: "Voce Predefinita",
      lbl_workspace: "Cartella in cui lavorare (facoltativa)",
      workspace_placeholder: "es. C:\\Users\\tuo\\Progetti\\MyApp",
      lbl_safety: "Modalità Sicurezza Predefinita",
      opt_confirm: "Conferma ogni azione",
      opt_auto: "Automatica (esegui subito senza conferma)",
      save_env: "Salva su .env",
      role_user: "TU",
      role_model: "LIVE",
      role_sys: "SYS",
      toast_status_err: "Errore caricamento stato: {msg}",
      toast_screen_started: "Condivisione schermo avviata.",
      toast_screen_err: "Condivisione schermo annullata/errore: {msg}",
      toast_mic_on: "Microfono attivo (PCM 16kHz + AEC).",
      toast_mic_err: "Errore microfono: {msg}",
      toast_key_needed: "Configura GEMINI_API_KEY prima di connetterti.",
      toast_live_ok: "Connesso a Gemini Live.",
      toast_ws_err: "Errore connessione WebSocket.",
      toast_session_ended: "Sessione terminata.",
      toast_emergency: "STOP EMERGENZA eseguito ({n} sessioni arrestate).",
      toast_emergency_err: "Errore arresto emergenza: {msg}",
      toast_safety_set: "Sicurezza impostata su {mode}.",
      toast_safety_err: "Errore aggiornamento sicurezza: {msg}",
      toast_dpi_ok: "Monitor rilevato: {w}x{h}",
      toast_dpi_err: "Test DPI fallito: {msg}",
      toast_models_ok: "Trovati {n} modelli Live compatibili.",
      toast_models_err: "Verifica modelli fallita: {msg}",
      toast_saved: "Configurazione salvata in .env.",
      toast_save_err: "Errore salvataggio: {msg}",
      toast_lang_set: "Lingua impostata su Italiano. Riconnetti Live per applicarla alla voce.",
      sys_ws_open: "WebSocket aperto, connessione a Gemini Live...",
      sys_live_ready: "Sessione Live attiva ({model} / {voice}).",
      sys_interrupted: "[Interrotto dall'utente]",
      sys_closed: "Sessione chiusa (code {code}).",
      sys_error: "ERRORE: {msg}",
    },
  };

  const state = {
    ws: null,
    wsStatus: "offline",
    lang: localStorage.getItem(LANG_STORAGE_KEY) === "it" ? "it" : "en",
    themePref: "system",
    safetyMode: "confirm",
    gridEnabled: localStorage.getItem(GRID_STORAGE_KEY) !== "0",
    config: null,
    screenStream: null,
    frameTimer: null,
    canvas: document.createElement("canvas"),
    diffCanvas: document.createElement("canvas"),
    prevFrameSig: null,
    lastFrameSentAt: 0,
    sentFrameCount: 0,
    lastFrameSize: "--",
    micStream: null,
    micCtx: null,
    micSource: null,
    micNode: null,
    micEnabled: false,
    micLent: false,
    playCtx: null,
    nextPlayTime: 0,
    speaking: false,
    speakingTimer: 0,
    activeAudioNodes: new Set(),
    approvalQueue: [],
    toolLogs: [],
    toolLogMap: new Map(),
    selectedCallId: null,
    lastFocusBeforeModal: null,
    deferredInstallPrompt: null,
    directScreen: false,
    startAfterReady: false,
    speech: new window.SpeechSpeed(1),
    voiceSample: null,
    welcomed: false,
    warnedOldExtension: false,
    skills: [],
    selectedSkillSlug: null,
    recording: false,
    recPollTimer: null,
  };

  const el = {
    connBadge: document.getElementById("connBadge"),
    telFps: document.getElementById("telFps"),
    telFrame: document.getElementById("telFrame"),
    telScreen: document.getElementById("telScreen"),
    telAgy: document.getElementById("telAgy"),
    telExt: document.getElementById("telExt"),
    telCdp: document.getElementById("telCdp"),
    telKey: document.getElementById("telKey"),
    modelLabel: document.getElementById("modelLabel"),
    safetySelect: document.getElementById("safetySelect"),
    langBtns: Array.from(document.querySelectorAll(".lang-btn")),
    themeSelect: document.getElementById("themeSelect"),
    installAppBtn: document.getElementById("installAppBtn"),
    openSkillsBtn: document.getElementById("openSkillsBtn"),
    openSettingsBtn: document.getElementById("openSettingsBtn"),
    endSessionBtn: document.getElementById("endSessionBtn"),
    emergencyStopBtn: document.getElementById("emergencyStopBtn"),
    screenVideo: document.getElementById("screenVideo"),
    viewportEmpty: document.getElementById("viewportEmpty"),
    viewportHud: document.getElementById("viewportHud"),
    welcomeModal: document.getElementById("welcomeModal"),
    welcomeForm: document.getElementById("welcomeForm"),
    welcomeKey: document.getElementById("welcomeKey"),
    welcomeError: document.getElementById("welcomeError"),
    welcomeSaveBtn: document.getElementById("welcomeSaveBtn"),
    welcomeDone: document.getElementById("welcomeDone"),
    startAllBtn: document.getElementById("startAllBtn"),
    screenImage: document.getElementById("screenImage"),
    playVoiceBtn: document.getElementById("playVoiceBtn"),
    cfgSpeed: document.getElementById("cfgSpeed"),
    cfgSpeedValue: document.getElementById("cfgSpeedValue"),
    cfgMemory: document.getElementById("cfgMemory"),
    openLogsBtn: document.getElementById("openLogsBtn"),
    connectBtn: document.getElementById("connectBtn"),
    shareScreenBtn: document.getElementById("shareScreenBtn"),
    sendFrameBtn: document.getElementById("sendFrameBtn"),
    micBtn: document.getElementById("micBtn"),
    micMeterFill: document.getElementById("micMeterFill"),
    fpsSelect: document.getElementById("fpsSelect"),
    gridToggleBtn: document.getElementById("gridToggleBtn"),
    launchCdpBtn: document.getElementById("launchCdpBtn"),
    transcriptLog: document.getElementById("transcriptLog"),
    clearTranscriptBtn: document.getElementById("clearTranscriptBtn"),
    textForm: document.getElementById("textForm"),
    textInput: document.getElementById("textInput"),
    sendTextBtn: document.getElementById("sendTextBtn"),
    approvalBanner: document.getElementById("approvalBanner"),
    approvalToolBadge: document.getElementById("approvalToolBadge"),
    approvalPreviewWrap: document.getElementById("approvalPreviewWrap"),
    approvalPreviewImg: document.getElementById("approvalPreviewImg"),
    approvalTargetMeta: document.getElementById("approvalTargetMeta"),
    approvalArgs: document.getElementById("approvalArgs"),
    approveBtn: document.getElementById("approveBtn"),
    rejectBtn: document.getElementById("rejectBtn"),
    approvalQueueHint: document.getElementById("approvalQueueHint"),
    testDesktopBtn: document.getElementById("testDesktopBtn"),
    clearLogBtn: document.getElementById("clearLogBtn"),
    toolTableBody: document.getElementById("toolTableBody"),
    detailTitle: document.getElementById("detailTitle"),
    detailStatus: document.getElementById("detailStatus"),
    detailContent: document.getElementById("detailContent"),
    settingsModal: document.getElementById("settingsModal"),
    settingsForm: document.getElementById("settingsForm"),
    closeSettingsBtn: document.getElementById("closeSettingsBtn"),
    cancelSettingsBtn: document.getElementById("cancelSettingsBtn"),
    saveSettingsBtn: document.getElementById("saveSettingsBtn"),
    cfgApiKey: document.getElementById("cfgApiKey"),
    toggleKeyBtn: document.getElementById("toggleKeyBtn"),
    cfgApiKeyHint: document.getElementById("cfgApiKeyHint"),
    cfgModel: document.getElementById("cfgModel"),
    modelSuggestions: document.getElementById("modelSuggestions"),
    refreshModelsBtn: document.getElementById("refreshModelsBtn"),
    cfgVoice: document.getElementById("cfgVoice"),
    cfgWorkspace: document.getElementById("cfgWorkspace"),
    cfgSafety: document.getElementById("cfgSafety"),
    skillsModal: document.getElementById("skillsModal"),
    closeSkillsBtn: document.getElementById("closeSkillsBtn"),
    recGoalInput: document.getElementById("recGoalInput"),
    recToggleBtn: document.getElementById("recToggleBtn"),
    recStatusBadge: document.getElementById("recStatusBadge"),
    skillsList: document.getElementById("skillsList"),
    newSkillBtn: document.getElementById("newSkillBtn"),
    skillEditorForm: document.getElementById("skillEditorForm"),
    skillNameInput: document.getElementById("skillNameInput"),
    skillModeSelect: document.getElementById("skillModeSelect"),
    skillDescInput: document.getElementById("skillDescInput"),
    skillBodyInput: document.getElementById("skillBodyInput"),
    deleteSkillBtn: document.getElementById("deleteSkillBtn"),
    saveSkillBtn: document.getElementById("saveSkillBtn"),
    toastStack: document.getElementById("toastStack"),
  };

  function t(key, vars = {}) {
    const table = I18N[state.lang] || I18N.en;
    let str = table[key] ?? I18N.en[key] ?? key;
    Object.entries(vars).forEach(([k, v]) => {
      str = str.replaceAll(`{${k}}`, String(v));
    });
    return str;
  }

  const update = { info: null, later: false };
  const upd = (id) => document.getElementById(id);

  function applyLanguage(lang, persist = true) {
    state.lang = lang === "it" ? "it" : "en";
    document.documentElement.lang = state.lang;
    if (persist) {
      localStorage.setItem(LANG_STORAGE_KEY, state.lang);
    }

    el.langBtns.forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.langTarget === state.lang);
    });

    document.querySelectorAll("[data-i18n]").forEach((node) => {
      node.textContent = t(node.dataset.i18n);
    });
    document.querySelectorAll("[data-i18n-html]").forEach((node) => {
      node.innerHTML = t(node.dataset.i18nHtml);
    });
    document.querySelectorAll("[data-i18n-placeholder]").forEach((node) => {
      node.placeholder = t(node.dataset.i18nPlaceholder);
    });
    document.querySelectorAll("[data-i18n-title]").forEach((node) => {
      node.title = t(node.dataset.i18nTitle);
    });

    // Update dynamic stateful labels
    renderUpdate();
    setConnStatus(state.wsStatus);
    el.shareScreenBtn.textContent = state.screenStream || state.directScreen ? t("stop_screen") : t("share_screen");
    el.micBtn.textContent = state.micEnabled ? t("mic_on") : t("mic_off");
    updateGridButtonUi();
    el.toggleKeyBtn.textContent = el.cfgApiKey.type === "password" ? t("show") : t("hide");
    if (state.config) {
      el.cfgApiKeyHint.textContent = state.config.has_api_key
        ? t("key_configured", { masked: state.config.api_key_masked })
        : t("key_missing");
    }
    if (state.toolLogs.length === 0) {
      renderToolTable();
      el.detailTitle.textContent = t("detail_title");
      el.detailContent.textContent = t("detail_empty");
    }
    renderApprovalBanner();
  }

  function timeNow() {
    return new Date().toLocaleTimeString(state.lang === "it" ? "it-IT" : "en-US", { hour12: false });
  }

  function showToast(message, kind = "ok", timeoutMs = 4200) {
    const node = document.createElement("div");
    node.className = `toast ${kind}`;
    const text = document.createElement("span");
    text.textContent = message;
    const close = document.createElement("button");
    close.type = "button";
    close.className = "toast-close";
    close.textContent = "x";
    close.addEventListener("click", () => node.remove());
    node.append(text, close);
    el.toastStack.appendChild(node);
    if (timeoutMs > 0) {
      window.setTimeout(() => node.remove(), timeoutMs);
    }
  }

  function resolveTheme(pref) {
    if (pref === "light" || pref === "dark") return pref;
    return systemThemeQuery.matches ? "dark" : "light";
  }

  function applyTheme(pref) {
    const allowed = new Set(["system", "light", "dark"]);
    const target = allowed.has(pref) ? pref : "system";
    state.themePref = target;
    document.documentElement.setAttribute("data-resolved-theme", resolveTheme(target));
    localStorage.setItem(THEME_STORAGE_KEY, target);
    el.themeSelect.value = target;
  }

  systemThemeQuery.addEventListener("change", () => {
    if (state.themePref === "system") {
      document.documentElement.setAttribute("data-resolved-theme", resolveTheme("system"));
    }
  });

  function updateSessionControls() {
    el.sendFrameBtn.disabled = !(state.wsStatus === "live" && state.screenStream);
    const anyActive = state.wsStatus !== "offline" || Boolean(state.screenStream) || state.micEnabled;
    el.endSessionBtn.disabled = !anyActive;
  }

  function setConnStatus(status) {
    state.wsStatus = status;
    el.connBadge.className = "badge";
    const label = status.toUpperCase();
    if (status === "live") {
      el.connBadge.classList.add("badge-live");
      el.connectBtn.textContent = t("disconnect");
      el.sendTextBtn.disabled = false;
    } else if (status === "connecting") {
      el.connBadge.classList.add("badge-connecting");
      el.connectBtn.textContent = t("cancel");
      el.sendTextBtn.disabled = true;
    } else {
      el.connectBtn.textContent = t("connect_live");
      el.sendTextBtn.disabled = true;
    }
    el.connBadge.innerHTML = `<span class="badge-dot"></span>${label}`;
    el.startAllBtn.textContent = status === "offline" ? t("start_all") : t("stop_all");
    el.startAllBtn.classList.toggle("btn-primary", status === "offline");
    updateSessionControls();
  }

  function updateSendFrameButton() {
    updateSessionControls();
  }

  function setSafetyUi(mode) {
    state.safetyMode = mode === "auto" ? "auto" : mode === "confirm" ? "confirm" : "smart";
    el.safetySelect.value = state.safetyMode;
  }

  async function apiFetch(url, options = {}) {
    const resp = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.detail || `HTTP ${resp.status}`);
    }
    return data;
  }

  function populateModelSuggestions(models) {
    el.modelSuggestions.innerHTML = "";
    (models || []).forEach((m) => {
      const opt = document.createElement("option");
      opt.value = m;
      el.modelSuggestions.appendChild(opt);
    });
  }

  // Jobs in the background: who does them, and the user's servers
  const work = {
    info: null,
    running: 0,
    chosen: { model: "", effort: "" },
    el: (id) => document.getElementById(id),

    showChoice(status) {
      work.el("cfgAlwaysAgy").checked = Boolean(status.always_antigravity);
      work.chosen = { model: status.agy_model || "", effort: status.agy_effort || "" };
      work.el("welcomeAgyItem").hidden = Boolean(status.agy_available);
      work.render();
    },

    options(select, pairs, value) {
      select.innerHTML = "";
      pairs.forEach(([id, label]) => {
        const opt = document.createElement("option");
        opt.value = id;
        opt.textContent = label;
        select.appendChild(opt);
      });
      select.value = pairs.some(([id]) => id === value) ? value : "";
    },

    render() {
      const info = work.info;
      const button = work.el("agyInstallBtn");
      const phase = info && info.install ? info.install.phase : "idle";
      const busy = phase === "installing" || phase === "signing_in";
      let text = t("agy_checking");
      if (busy) text = t(`agy_${phase}`);
      else if (info && phase === "error" && !info.signed_in) text = t(`agy_error_${info.install.reason}`);
      else if (info && !info.installed) text = t("agy_missing");
      else if (info && !info.signed_in) text = t("agy_signin");
      else if (info) {
        const model = info.models.find((m) => m.id === work.el("cfgAgyModel").value);
        const group = info.quota.find((g) => (model ? g.models.includes(model.name) : true));
        text = group
          ? t("agy_quota", { name: group.name, n: Math.round(group.left * 100), when: new Date(group.resets).toLocaleString(state.lang === "it" ? "it-IT" : "en-GB", { weekday: "long", hour: "2-digit", minute: "2-digit" }) })
          : t("agy_ready");
      }
      work.el("agyState").textContent = text;
      button.hidden = !info || busy || info.signed_in;
      button.textContent = info && info.installed ? t("agy_login") : t("agy_install");
      const ready = Boolean(info && info.models.length);
      work.el("agyChoices").hidden = !ready;
    },

    renderChoices() {
      const models = (work.info && work.info.models) || [];
      work.options(work.el("cfgAgyModel"), [["", t("work_model_auto")], ...models.map((m) => [m.id, m.name])], work.chosen.model);
      work.renderEfforts(work.chosen.effort);
      work.el("cfgAgyModel").setAttribute("aria-label", t("work_model"));
      work.el("cfgAgyEffort").setAttribute("aria-label", t("work_effort"));
    },

    renderEfforts(value) {
      const model = ((work.info && work.info.models) || []).find((m) => m.id === work.el("cfgAgyModel").value);
      const efforts = model ? model.efforts : ["low", "medium", "high"];
      work.options(work.el("cfgAgyEffort"), [["", t("work_effort_auto")], ...efforts.map((e) => [e, t(`work_effort_${e}`)])], value);
      work.el("cfgAgyEffort").disabled = !efforts.length;
      work.render();
    },

    async load() {
      work.render();
      try {
        work.info = await apiFetch("/api/work");
        work.renderChoices();
      } catch (_) { /* the page still works without */ }
    },

    async install() {
      work.info = { ...(work.info || { installed: false, signed_in: false, models: [], quota: [] }) };
      let before = "";
      try {
        work.info.install = await apiFetch("/api/work/install", { method: "POST" });
        while (["installing", "signing_in"].includes(work.info.install.phase)) {
          if (work.info.install.phase !== before) showToast(t(`agy_${work.info.install.phase}`), "ok", 12000);
          before = work.info.install.phase;
          work.render();
          await new Promise((next) => window.setTimeout(next, 2000));
          work.info = await apiFetch("/api/work");
        }
        const done = work.info.install.phase === "done";
        showToast(t(done ? "agy_done" : `agy_error_${work.info.install.reason}`), done ? "ok" : "error", 9000);
        work.renderChoices();
        await refreshStatus();
      } catch (err) {
        showToast(err.message, "error");
      }
    },

    addServer(server) {
      const row = document.createElement("div");
      row.className = "server-row";
      [["name", 2], ["host", 2], ["user", 1], ["port", 0], ["key", 4]].forEach(([field, grow]) => {
        const input = document.createElement("input");
        input.className = "input";
        input.dataset.field = field;
        input.placeholder = t(`server_${field}`);
        input.setAttribute("aria-label", t(`server_${field}`));
        input.value = server[field] || (field === "port" ? "22" : "");
        input.autocomplete = "off";
        input.spellcheck = false;
        input.style.flex = grow ? `${grow} 1 ${field === "key" ? 200 : 90}px` : "0 0 58px";
        row.appendChild(input);
      });
      const said = document.createElement("span");
      said.className = "field-hint";
      const button = (key, run) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "btn btn-xs";
        b.textContent = t(key);
        b.addEventListener("click", run);
        row.appendChild(b);
        return b;
      };
      const test = button("server_test", async () => {
        test.disabled = true;
        said.textContent = t("server_testing");
        if (await work.saveServers()) {
          const name = row.querySelector("[data-field=name]").value.trim();
          const res = await apiFetch("/api/servers/test", { method: "POST", body: JSON.stringify({ name }) }).catch((err) => ({ ok: false, detail: err.message }));
          said.textContent = res.ok ? t("server_ok", { detail: res.detail }) : res.reason ? t(`server_fail_${res.reason}`) : res.detail;
        } else said.textContent = "";
        test.disabled = false;
      });
      button("server_remove", () => row.remove());
      row.appendChild(said);
      work.el("serverRows").appendChild(row);
      return row;
    },

    async loadServers() {
      work.el("serverError").textContent = "";
      const { servers } = await apiFetch("/api/servers");
      work.el("serverRows").innerHTML = "";
      servers.forEach((s) => work.addServer(s));
      work.shownServers = JSON.stringify(work.readServers());
    },

    readServers() {
      return [...work.el("serverRows").children]
        .map((row) => Object.fromEntries([...row.querySelectorAll("input")].map((i) => [i.dataset.field, i.value.trim()])))
        .filter((s) => s.name || s.host || s.user || s.key);
    },

    async saveServers() {
      const servers = work.readServers();
      work.el("serverError").textContent = "";
      if (JSON.stringify(servers) === work.shownServers) return true;
      try {
        await apiFetch("/api/servers", { method: "POST", body: JSON.stringify({ servers }) });
        work.shownServers = JSON.stringify(servers);
        return true;
      } catch (err) {
        const known = ["name", "host", "user", "port", "key", "key_public", "key_content", "twice"].find((k) => err.message === k);
        work.el("serverError").textContent = known ? t(`server_err_${known}`) : err.message;
        work.el("serverError").scrollIntoView({ block: "center" });
        return false;
      }
    },
  };
  work.el("cfgAgyModel").addEventListener("change", () => work.renderEfforts(work.el("cfgAgyEffort").value));
  work.el("agyInstallBtn").addEventListener("click", () => work.install());
  work.el("serverAddBtn").addEventListener("click", () => work.addServer({}).querySelector("input").focus());
  // Without the silent mode, closing the window ends the program and the job with it: the browser asks whether that is wanted
  window.addEventListener("beforeunload", (ev) => {
    const stays = state.config && state.config.silent_mode && state.config.can_stay;
    if (work.running > 0 && !stays) ev.preventDefault();
  });

  // The phone: a key, then a code that proves whose chat it is. These buttons act at once, without "Save"
  const phone = {
    info: { state: "off" },
    timer: 0,

    showChoice(status) {
      work.el("cfgSilent").checked = Boolean(status.silent_mode);
      work.el("cfgAutostart").checked = Boolean(status.autostart);
      work.el("cfgAwake").checked = Boolean(status.keep_awake);
      work.el("cfgSilent").disabled = !status.can_stay;
      work.el("cfgSilent").title = status.can_stay ? "" : t("stay_source");
      phone.renderStay();
    },

    renderStay() {
      work.el("cfgAutostart").disabled = !work.el("cfgSilent").checked || work.el("cfgSilent").disabled;
      if (!work.el("cfgSilent").checked) work.el("cfgAutostart").checked = false;
      phone.render();
    },

    render(error = "") {
      const info = phone.info;
      const known = info.state !== "off";
      const pairing = known && !info.paired;
      work.el("phoneNew").hidden = known;
      work.el("phonePair").hidden = !pairing || !info.code;
      work.el("phoneCode").textContent = info.code || "";
      work.el("phoneOpenBtn").textContent = t("phone_open", { bot: info.bot || "bot" });
      work.el("phoneCodeBtn").hidden = !pairing || Boolean(info.code);
      work.el("phoneTestBtn").hidden = info.state !== "connected";
      work.el("phoneForgetBtn").hidden = !known;
      work.el("phoneKey").setAttribute("aria-label", t("phone_key_ph"));
      const name = info.state === "pairing" && !info.code ? "expired" : info.state;
      let text = error || t(`phone_state_${name}`, { bot: info.bot });
      if (!error && info.state === "connected" && !work.el("cfgSilent").checked && !work.el("cfgSilent").disabled) text += ` ${t("phone_stay_tip")}`;
      work.el("phoneState").textContent = text;
      work.el("phoneState").classList.toggle("welcome-error", Boolean(error) || ["refused", "conflict"].includes(info.state));
    },

    // While the settings are open the state is followed: the code may be written at any moment
    async follow() {
      window.clearTimeout(phone.timer);
      if (!el.settingsModal.classList.contains("open")) return;
      const before = phone.info.state;
      try {
        phone.info = await apiFetch("/api/phone");
        if (before !== phone.info.state) phone.render();
        else if (phone.info.state === "pairing") phone.render();
      } catch (_) { /* tried again below */ }
      phone.timer = window.setTimeout(phone.follow, 2000);
    },

    async act(action, button, more = {}) {
      button.disabled = true;
      try {
        const res = await apiFetch("/api/phone", { method: "POST", body: JSON.stringify({ action, ...more }) });
        if (res.state) phone.info = res;
        phone.render(res.reason ? t(`phone_err_${res.reason}`) : "");
        return res;
      } catch (err) {
        phone.render(err.message);
        return { ok: false };
      } finally {
        button.disabled = false;
      }
    },
  };
  work.el("cfgSilent").addEventListener("change", () => phone.renderStay());
  work.el("phoneConnectBtn").addEventListener("click", async (ev) => {
    const input = work.el("phoneKey");
    const res = await phone.act("connect", ev.currentTarget, { key: input.value });
    if (res.ok) input.value = "";
  });
  work.el("phoneKey").addEventListener("keydown", (ev) => {
    if (ev.key !== "Enter") return;
    ev.preventDefault(); // Enter would save and close the settings
    work.el("phoneConnectBtn").click();
  });
  work.el("phoneFatherBtn").addEventListener("click", (ev) => phone.act("open_father", ev.currentTarget));
  work.el("phoneOpenBtn").addEventListener("click", (ev) => phone.act("open_bot", ev.currentTarget));
  work.el("phoneCodeBtn").addEventListener("click", (ev) => phone.act("new_code", ev.currentTarget));
  work.el("phoneForgetBtn").addEventListener("click", (ev) => phone.act("forget", ev.currentTarget));
  work.el("phoneTestBtn").addEventListener("click", async (ev) => {
    const res = await phone.act("test", ev.currentTarget);
    showToast(t(res.ok ? "phone_tested" : "phone_not_tested"), res.ok ? "ok" : "error");
  });

  // What is done by itself, the calendar it reads and the mailbox it writes to. These buttons too act at once
  const plans = {
    info: { plans: [], calendars: [], mail: {}, telegram: false },
    timer: 0,
    busy: () => plans.info.plans.some((p) => p.running),

    say(id, text = "", bad = false) {
      work.el(id).textContent = text;
      work.el(id).classList.toggle("welcome-error", bad);
    },

    when: (iso) => new Date(iso).toLocaleString(state.lang === "it" ? "it-IT" : "en-GB", { weekday: "short", hour: "2-digit", minute: "2-digit" }),

    renderForm() {
      const days = work.el("planDays");
      const chosen = days.value || "weekdays";
      const locale = state.lang === "it" ? "it-IT" : "en-GB";
      const names = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"].map((d, i) => {
        const name = new Date(2024, 0, 1 + i).toLocaleDateString(locale, { weekday: "long" }); // that January 1st was a Monday
        return [d, name.charAt(0).toUpperCase() + name.slice(1)];
      });
      work.options(days, [["weekdays", t("plan_weekdays")], ["every_day", t("plan_every_day")], ["weekend", t("plan_weekend")], ...names, ["first", t("plan_first")]], chosen);
      work.el("planText").placeholder = t(`plan_text_${work.el("planWhat").value}`);
      document.querySelectorAll("[data-i18n-label]").forEach((node) => node.setAttribute("aria-label", t(node.dataset.i18nLabel)));
    },

    button(key, run, tip) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "btn btn-xs";
      b.textContent = t(key);
      if (tip) b.title = t(tip);
      b.addEventListener("click", () => run(b));
      return b;
    },

    row(plan) {
      const row = document.createElement("li");
      const on = document.createElement("input");
      Object.assign(on, { type: "checkbox", className: "switch", checked: plan.on, title: t("plan_switch") });
      on.setAttribute("role", "switch");
      const what = document.createElement("span");
      what.className = "plan-what";
      const title = document.createElement("strong");
      title.textContent = plan.what === "reminder" || plan.what === "job" ? plan.text : t("plan_report") + (plan.text ? ` + ${plan.text}` : "");
      on.setAttribute("aria-label", `${t("plan_switch")}: ${title.textContent}`);
      on.addEventListener("change", () => plans.act("/api/plans", { action: on.checked ? "on" : "off", id: plan.id }, on));
      const more = document.createElement("span");
      more.className = "field-hint";
      const next = plan.running ? t("plan_doing") : !plan.on ? t("plan_paused") : plan.next ? t("plan_next", { when: plan.next }) : t("plan_over");
      const said = [plan.when, next];
      if (plan.outcome && !plan.running) {
        const when = plans.when(plan.outcome.at);
        said.push(plan.outcome.ok ? t("plan_last_ok", { when }) : t("plan_last_bad", { when, text: plan.outcome.text.slice(0, 160) }));
        more.title = plan.outcome.text;
      }
      more.textContent = said.join(" · ");
      what.append(title, more);
      const run = plans.button("plan_run", async (b) => {
        const res = await plans.act("/api/plans", { action: "run_now", id: plan.id }, b);
        if (res.ok) plans.say("planSaid", t("plan_started"));
      }, "plan_run_tip");
      run.disabled = Boolean(plan.running);
      row.append(on, what, run, plans.button("server_remove", (b) => plans.act("/api/plans", { action: "remove", id: plan.id }, b)));
      return row;
    },

    render() {
      const { info } = plans;
      plans.renderForm();
      const rows = work.el("planRows");
      rows.replaceChildren(...info.plans.map(plans.row));
      if (!info.plans.length) {
        const empty = document.createElement("li");
        empty.className = "field-hint";
        empty.textContent = t("plan_empty");
        rows.append(empty);
      }
      work.el("calRows").replaceChildren(...info.calendars.map((c) => {
        const row = document.createElement("li");
        const name = document.createElement("span");
        name.className = "plan-what";
        name.textContent = c.name;
        row.append(name, plans.button("cal_remove", (b) => plans.act("/api/calendars", { action: "remove", id: c.id }, b)));
        return row;
      }));
      work.el("calCount").textContent = info.calendars.length ? info.calendars.map((c) => c.name).join(", ") : t("cal_none");
      work.el("mailState").textContent = info.mail.ready ? info.mail.address : t("mail_none");
      work.el("mailForgetBtn").hidden = !info.mail.ready;
    },

    async load() {
      try {
        plans.info = await apiFetch("/api/plans");
        work.el("mailAddress").value = plans.info.mail.address || "";
        work.el("mailServer").value = plans.info.mail.server || "";
      } catch (_) { /* the rest of the settings still works */ }
      plans.render();
    },

    // While the settings are open: something may be going on, or come from the voice
    async follow() {
      window.clearTimeout(plans.timer);
      if (!el.settingsModal.classList.contains("open")) return;
      try {
        const now = await apiFetch("/api/plans");
        if (JSON.stringify(now) !== JSON.stringify(plans.info)) {
          plans.info = now;
          plans.render();
        }
      } catch (_) { /* tried again below */ }
      plans.timer = window.setTimeout(plans.follow, 3000);
    },

    async act(path, body, button) {
      button.disabled = true;
      try {
        const res = await apiFetch(path, { method: "POST", body: JSON.stringify(body) });
        plans.info = { plans: res.plans, calendars: res.calendars, mail: res.mail, telegram: res.telegram };
        plans.render();
        return res;
      } catch (err) {
        plans.say("planSaid", err.message, true);
        return { ok: false };
      } finally {
        button.disabled = false;
      }
    },

    async add(button) {
      const [what, days, time, deliver, text] = ["planWhat", "planDays", "planTime", "planDeliver", "planText"].map((id) => work.el(id).value.trim());
      const wrong = !time ? "time" : what !== "report" && !text ? "text"
        : deliver.includes("telegram") && !plans.info.telegram ? "telegram" : deliver.includes("email") && !plans.info.mail.ready ? "email" : "";
      if (wrong) {
        plans.say("planSaid", t(`plan_err_${wrong}`), true);
        return;
      }
      const res = await plans.act("/api/plans", { action: "add", what, text, time, deliver, ...(days === "first" ? { month_day: 1 } : { days }) }, button);
      if (res.reason) plans.say("planSaid", t(`plan_err_${res.reason}`), true);
      if (!res.ok) return;
      work.el("planText").value = "";
      const stays = work.el("cfgSilent").checked || work.el("cfgSilent").disabled;
      plans.say("planSaid", t("plan_added") + (stays ? "" : ` ${t("plan_stay_tip")}`));
      if (what === "report" && !plans.info.calendars.length) work.el("calBox").open = true;
    },

    async addCalendar(button) {
      plans.say("calSaid", t("cal_reading"));
      const res = await plans.act("/api/calendars", { action: "add", address: work.el("calAddress").value }, button);
      if (res.ok) work.el("calAddress").value = "";
      plans.say("calSaid", res.ok ? t("cal_ok", { name: res.calendars.at(-1).name }) : res.reason ? t(`cal_err_${res.reason}`) : "", !res.ok);
    },

    async saveMail(button) {
      const [address, password, server] = ["mailAddress", "mailPassword", "mailServer"].map((id) => work.el(id).value);
      plans.say("mailSaid", t("mail_sending"));
      const res = await plans.act("/api/mail", { action: "save", address, password, server }, button);
      if (res.ok) {
        work.el("mailPassword").value = "";
        work.el("mailServer").value = res.mail.server;
      }
      plans.say("mailSaid", res.ok ? t("mail_ok") : res.reason ? t(`mail_err_${res.reason}`) : "", !res.ok);
    },

    // What was ready while nobody was talking: a conversation brings it by itself
    async news() {
      if (state.ws) return;
      try {
        (await apiFetch("/api/plans/news")).news.forEach(plans.show);
      } catch (_) { /* the program may be closing */ }
    },

    show(item) {
      sealTranscriptTurn();
      appendTranscript("sys", `${item.title}\n${item.text}`);
      sealTranscriptTurn();
      showToast(item.title, item.ok ? "ok" : "warn", 12000);
    },
  };
  work.el("planWhat").addEventListener("change", () => plans.renderForm());
  work.el("planAddBtn").addEventListener("click", (ev) => plans.add(ev.currentTarget));
  work.el("calAddBtn").addEventListener("click", (ev) => plans.addCalendar(ev.currentTarget));
  work.el("calGoogleBtn").addEventListener("click", (ev) => plans.act("/api/calendars", { action: "open_google" }, ev.currentTarget));
  work.el("mailSaveBtn").addEventListener("click", (ev) => plans.saveMail(ev.currentTarget));
  work.el("mailGoogleBtn").addEventListener("click", (ev) => plans.act("/api/mail", { action: "open_google" }, ev.currentTarget));
  work.el("mailForgetBtn").addEventListener("click", async (ev) => {
    await plans.act("/api/mail", { action: "forget" }, ev.currentTarget);
    ["mailAddress", "mailServer"].forEach((id) => { work.el(id).value = ""; });
    plans.say("mailSaid");
  });
  [["planText", "planAddBtn"], ["planTime", "planAddBtn"], ["calAddress", "calAddBtn"], ["mailAddress", "mailSaveBtn"], ["mailPassword", "mailSaveBtn"], ["mailServer", "mailSaveBtn"]].forEach(([input, button]) => {
    work.el(input).addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter") return;
      ev.preventDefault(); // Enter would save and close the settings
      work.el(button).click();
    });
  });
  window.setInterval(plans.news, 15000);

  function applyStatus(status) {
    state.config = status;
    el.modelLabel.textContent = status.model || "--";
    el.telAgy.textContent = status.agy_available ? "OK" : "MISSING";
    const extOk = Boolean(status.extension && status.extension.connected);
    el.telExt.textContent = extOk ? "ON" : "OFF";
    const cdpOk = Boolean(status.cdp && status.cdp.available);
    el.telCdp.textContent = cdpOk ? `:${status.cdp_port || 9222}` : "OFF";
    el.launchCdpBtn.classList.toggle("btn-active", cdpOk);
    el.telKey.textContent = status.has_api_key ? status.api_key_masked : "NONE";
    if (status.screen && status.screen.width) {
      el.telScreen.textContent = `${status.screen.width}x${status.screen.height}`;
    } else {
      el.telScreen.textContent = "--";
    }
    setSafetyUi(status.safety_mode);

    if (!localStorage.getItem(LANG_STORAGE_KEY) && status.language) {
      applyLanguage(status.language, false);
    }

    if (!status.has_api_key && !state.welcomed) {
      state.welcomed = true;
      openWelcome();
    }
    populateModelSuggestions(status.preset_models);
    el.cfgVoice.innerHTML = "";
    (status.preset_voices || ["Kore"]).forEach((v) => {
      const opt = document.createElement("option");
      opt.value = v;
      const style = VOICE_STYLES[v];
      opt.textContent = style ? `${v} (${style[state.lang === "it" ? 1 : 0]})` : v;
      el.cfgVoice.appendChild(opt);
    });

    el.cfgModel.value = !status.model || status.model === "auto" ? "" : status.model;
    setSpeed(status.speech_speed || 1);
    warnOldExtension(status);
    el.cfgVoice.value = status.voice || "Kore";
    el.cfgWorkspace.value = status.agy_workspace || "";
    el.cfgSafety.value = status.safety_mode || "confirm";
    work.showChoice(status);
    phone.showChoice(status);
    el.cfgApiKeyHint.textContent = status.has_api_key
      ? t("key_configured", { masked: status.api_key_masked })
      : t("key_missing");
  }

  function warnOldExtension(status) {
    if (state.warnedOldExtension || !status.extension || !status.extension.outdated) return;
    state.warnedOldExtension = true;
    showToast(t("toast_ext_old"), "warn", 15000);
  }

  function setSpeed(rate) {
    state.speech.setRate(rate);
    el.cfgSpeed.value = String(state.speech.rate);
    el.cfgSpeedValue.textContent = `${state.speech.rate.toFixed(2)}x`;
  }

  async function refreshStatus() {
    try {
      const status = await apiFetch("/api/status");
      applyStatus(status);
    } catch (err) {
      showToast(t("toast_status_err", { msg: err.message }), "error");
    }
  }

  function appendTranscript(role, text) {
    const raw = text || "";
    const clean = raw.trim();
    if (!raw) return;
    const last = el.transcriptLog.lastElementChild;
    if (last && last.dataset.role === role && role !== "sys" && !last.dataset.sealed) {
      const body = last.querySelector(".transcript-text");
      if (body) {
        body.textContent += raw; // chunks carry their own spacing: adding one would split words
        el.transcriptLog.scrollTop = el.transcriptLog.scrollHeight;
        return;
      }
    }
    if (!clean) return;
    const row = document.createElement("div");
    row.className = "transcript-entry";
    row.dataset.role = role;
    const roleEl = document.createElement("span");
    roleEl.className = `transcript-role ${role}`;
    roleEl.textContent = role === "user" ? t("role_user") : role === "model" ? t("role_model") : t("role_sys");
    const textEl = document.createElement("span");
    textEl.className = "transcript-text";
    textEl.textContent = raw.trimStart();
    row.append(roleEl, textEl);
    el.transcriptLog.appendChild(row);
    el.transcriptLog.scrollTop = el.transcriptLog.scrollHeight;
  }

  function sealTranscriptTurn() {
    const last = el.transcriptLog.lastElementChild;
    if (last) last.dataset.sealed = "1";
  }

  function upsertToolLog(evt) {
    const id = evt.call_id;
    let entry = state.toolLogMap.get(id);
    if (!entry) {
      entry = {
        call_id: id,
        time: timeNow(),
        tool: evt.tool || "unknown",
        args: evt.args || {},
        status: evt.status || "running",
        duration_ms: evt.duration_ms ?? null,
        result: evt.result ?? null,
        stream_lines: [],
      };
      state.toolLogMap.set(id, entry);
      state.toolLogs.unshift(entry);
      while (state.toolLogs.length > 200) state.toolLogMap.delete(state.toolLogs.pop().call_id);
    } else {
      if (evt.status) entry.status = evt.status;
      if (evt.duration_ms !== undefined && evt.duration_ms !== null) entry.duration_ms = evt.duration_ms;
      if (evt.result !== undefined && evt.result !== null) entry.result = evt.result;
      if (evt.stream_line) {
        entry.stream_lines.push(evt.stream_line);
        if (entry.stream_lines.length > 200) entry.stream_lines.shift();
      }
    }
    renderToolTable();
    if (state.selectedCallId === id || !state.selectedCallId) {
      state.selectedCallId = id;
      renderDetailDrawer(entry);
    }
  }

  function renderToolTable() {
    if (state.toolLogs.length === 0) {
      el.toolTableBody.innerHTML =
        `<tr><td colspan="5" class="empty-cell">${t("table_empty")}</td></tr>`;
      return;
    }
    el.toolTableBody.innerHTML = "";
    state.toolLogs.forEach((entry) => {
      const tr = document.createElement("tr");
      if (entry.call_id === state.selectedCallId) tr.classList.add("selected");
      tr.addEventListener("click", () => {
        state.selectedCallId = entry.call_id;
        renderToolTable();
        renderDetailDrawer(entry);
      });

      const tdTime = document.createElement("td");
      tdTime.className = "mono tabular";
      tdTime.textContent = entry.time;

      const tdTool = document.createElement("td");
      tdTool.className = "mono";
      tdTool.textContent = entry.tool;

      const tdArgs = document.createElement("td");
      tdArgs.className = "mono";
      tdArgs.textContent = JSON.stringify(entry.args);

      const tdStatus = document.createElement("td");
      const badge = document.createElement("span");
      badge.className = `badge badge-${entry.status}`;
      badge.textContent = entry.status;
      tdStatus.appendChild(badge);

      const tdDur = document.createElement("td");
      tdDur.className = "mono tabular";
      tdDur.style.textAlign = "right";
      tdDur.textContent = entry.duration_ms !== null ? `${entry.duration_ms}ms` : "--";

      tr.append(tdTime, tdTool, tdArgs, tdStatus, tdDur);
      el.toolTableBody.appendChild(tr);
    });
  }

  function renderDetailDrawer(entry) {
    if (!entry) return;
    el.detailTitle.textContent = `${entry.tool} · ${entry.call_id.slice(0, 12)}`;
    el.detailStatus.textContent = entry.status.toUpperCase();
    const parts = [`ARGS:\n${JSON.stringify(entry.args, null, 2)}`];
    if (entry.stream_lines.length > 0) {
      parts.push(`STREAM:\n${entry.stream_lines.join("\n")}`);
    }
    if (entry.result !== null) {
      parts.push(`RESULT:\n${JSON.stringify(entry.result, null, 2)}`);
    }
    el.detailContent.textContent = parts.join("\n\n");
  }

  function renderApprovalBanner() {
    const head = state.approvalQueue[0];
    if (!head) {
      el.approvalBanner.classList.remove("active");
      el.approvalPreviewWrap.style.display = "none";
      el.approvalPreviewImg.removeAttribute("src");
      return;
    }
    el.approvalBanner.classList.add("active");
    el.approvalToolBadge.textContent = head.tool;
    el.approvalArgs.textContent = JSON.stringify(head.args, null, 2);

    if (head.preview_image) {
      el.approvalPreviewImg.src = head.preview_image;
      const r = head.resolved || {};
      const method = r.method ? String(r.method).toUpperCase() : "TARGET";
      const coords =
        r.x_px !== undefined && r.y_px !== undefined
          ? `PX ${r.x_px},${r.y_px} · NORM ${r.x_norm},${r.y_norm}`
          : "";
      el.approvalTargetMeta.textContent = [method, r.label || "", coords].filter(Boolean).join("\n");
      el.approvalPreviewWrap.style.display = "flex";
    } else {
      el.approvalPreviewWrap.style.display = "none";
      el.approvalPreviewImg.removeAttribute("src");
    }

    el.approvalQueueHint.textContent =
      state.approvalQueue.length > 1 ? t("queue_more", { n: state.approvalQueue.length - 1 }) : "";
  }

  function sendApprovalDecision(approved) {
    const head = state.approvalQueue.shift();
    if (!head) return;
    renderApprovalBanner();
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(
        JSON.stringify({
          type: "approval_decision",
          call_id: head.call_id,
          approved: Boolean(approved),
        })
      );
    }
  }

  function ensurePlaybackContext() {
    if (!state.playCtx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      state.playCtx = new AudioCtx({ sampleRate: 24000 });
    }
    if (state.playCtx.state === "suspended") {
      state.playCtx.resume().catch(() => {});
    }
    return state.playCtx;
  }

  function enqueuePcm24k(arrayBuffer) {
    const ctx = ensurePlaybackContext();
    const int16 = new Int16Array(arrayBuffer);
    if (int16.length === 0) return;

    const spoken = new Float32Array(int16.length);
    for (let i = 0; i < int16.length; i++) {
      spoken[i] = int16[i] / 0x8000;
    }
    playSamples(ctx, state.speech.process(spoken));
  }

  function finishSpeech() {
    const rest = state.speech.flush();
    if (rest.length) playSamples(ensurePlaybackContext(), rest);
  }

  function playSamples(ctx, float32) {
    if (!float32.length) return;
    const audioBuf = ctx.createBuffer(1, float32.length, 24000);
    audioBuf.copyToChannel(float32, 0);

    const src = ctx.createBufferSource();
    src.buffer = audioBuf;
    src.connect(ctx.destination);

    const now = ctx.currentTime;
    const startAt = Math.max(now + 0.02, state.nextPlayTime);
    state.nextPlayTime = startAt + audioBuf.duration;

    state.activeAudioNodes.add(src);
    src.onended = () => {
      state.activeAudioNodes.delete(src);
    };
    src.start(startAt);
    noteSpeaking((state.nextPlayTime - now) * 1000);
  }

  // The bridge needs to know when the voice is really over: audio arrives faster than it is played.
  function noteSpeaking(ms) {
    clearTimeout(state.speakingTimer);
    const tell = (on) => {
      if (state.speaking === on || !state.ws || state.ws.readyState !== WebSocket.OPEN) return;
      state.speaking = on;
      state.ws.send(JSON.stringify({ type: "speaking", on }));
    };
    if (ms > 0) tell(true);
    state.speakingTimer = setTimeout(() => tell(false), Math.max(0, ms));
  }

  function flushAudioPlayback() {
    state.activeAudioNodes.forEach((node) => {
      try { node.stop(); } catch (_) {}
    });
    state.activeAudioNodes.clear();
    state.speech.reset();
    state.nextPlayTime = 0;
    noteSpeaking(0);
  }

  function sendPrefixedBinary(prefix, payloadBuffer) {
    if (!state.ws || state.ws.readyState !== WebSocket.OPEN) return;
    const src = new Uint8Array(payloadBuffer);
    const out = new Uint8Array(1 + src.byteLength);
    out[0] = prefix;
    out.set(src, 1);
    state.ws.send(out.buffer);
  }

  function drawCoordinateGrid(ctx, w, h) {
    ctx.save();
    ctx.lineWidth = 1;
    ctx.strokeStyle = "rgba(26, 115, 232, 0.34)";
    ctx.font = "600 11px Consolas, monospace";
    ctx.textBaseline = "top";

    for (let i = 1; i <= 9; i++) {
      const val = i * 100;
      const gx = Math.round((w * i) / 10) + 0.5;
      const gy = Math.round((h * i) / 10) + 0.5;

      ctx.beginPath();
      ctx.moveTo(gx, 0);
      ctx.lineTo(gx, h);
      ctx.stroke();

      ctx.beginPath();
      ctx.moveTo(0, gy);
      ctx.lineTo(w, gy);
      ctx.stroke();

      ctx.fillStyle = "rgba(19, 19, 20, 0.75)";
      ctx.fillRect(gx - 14, 2, 28, 13);
      ctx.fillRect(2, gy - 7, 28, 13);
      ctx.fillStyle = "#8ab4f8";
      ctx.fillText(String(val), gx - 11, 3);
      ctx.fillText(String(val), 5, gy - 6);
    }
    ctx.restore();
  }

  function updateGridButtonUi() {
    el.gridToggleBtn.textContent = state.gridEnabled ? t("grid_on") : t("grid_off");
    el.gridToggleBtn.classList.toggle("btn-active", state.gridEnabled);
  }

  function captureAndSendFrame(force = false) {
    if (!state.screenStream || !state.ws || state.ws.readyState !== WebSocket.OPEN) return;
    const video = el.screenVideo;
    if (!video.videoWidth || !video.videoHeight) return;

    // Adaptive frame-diff skip: avoid resending static identical frames (heartbeat every 4s)
    const now = Date.now();
    const sigW = 96;
    const sigH = 54;
    if (state.diffCanvas.width !== sigW) {
      state.diffCanvas.width = sigW;
      state.diffCanvas.height = sigH;
    }
    const dctx = state.diffCanvas.getContext("2d", { willReadFrequently: true });
    dctx.drawImage(video, 0, 0, sigW, sigH);
    const cur = dctx.getImageData(0, 0, sigW, sigH).data;
    if (!force && now - state.lastFrameSentAt < 4000 && state.prevFrameSig) {
      // Count changed cells instead of averaging: a small dialog or a typed word must not be averaged away.
      let changed = 0;
      for (let i = 0; i < cur.length; i += 4) {
        const delta = Math.abs(cur[i] - state.prevFrameSig[i])
          + Math.abs(cur[i + 1] - state.prevFrameSig[i + 1])
          + Math.abs(cur[i + 2] - state.prevFrameSig[i + 2]);
        if (delta > 24) changed += 1;
      }
      if (changed < 2) return;
    }
    state.prevFrameSig = cur;
    state.lastFrameSentAt = now;

    const maxW = 1280;
    const scale = Math.min(1, maxW / video.videoWidth);
    const w = Math.max(1, Math.round(video.videoWidth * scale));
    const h = Math.max(1, Math.round(video.videoHeight * scale));
    state.canvas.width = w;
    state.canvas.height = h;
    const ctx = state.canvas.getContext("2d");
    ctx.drawImage(video, 0, 0, w, h);
    if (state.gridEnabled && state.screenSurface === "monitor") {
      drawCoordinateGrid(ctx, w, h);
    }

    state.canvas.toBlob(
      async (blob) => {
        if (!blob || !state.ws || state.ws.readyState !== WebSocket.OPEN) return;
        const buf = await blob.arrayBuffer();
        sendPrefixedBinary(PREFIX_VIDEO, buf);
        state.sentFrameCount += 1;
        state.lastFrameSize = `${w}x${h}`;
        const fps = Number(el.fpsSelect.value) || 1;
        el.telFrame.textContent = state.lastFrameSize;
        el.telFps.textContent = fps.toFixed(1);
        el.viewportHud.textContent = `${fps.toFixed(1)} FPS · ${w}x${h} · #${state.sentFrameCount} · COORDS 0-1000`;
      },
      "image/jpeg",
      0.7
    );
  }

  // The program takes the picture of the screen by itself: nothing to choose, and it is always the whole monitor.
  function setDirectScreen(on) {
    state.directScreen = on;
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      const fps = Number(el.fpsSelect.value) || 1;
      state.ws.send(JSON.stringify({ type: "screen_direct", on, fps, grid: state.gridEnabled }));
      el.telFps.textContent = on ? fps.toFixed(1) : "0.0";
    }
    el.screenImage.classList.toggle("active", on);
    if (!on) el.screenImage.removeAttribute("src");
    el.viewportEmpty.style.display = on || state.screenStream ? "none" : "block";
    el.viewportHud.textContent = "IDLE · COORDS 0-1000";
    el.shareScreenBtn.textContent = on || state.screenStream ? t("stop_screen") : t("share_screen");
    el.shareScreenBtn.classList.toggle("btn-active", on || Boolean(state.screenStream));
  }

  function showDirectFrame(buffer) {
    if (!state.directScreen) return;
    const old = el.screenImage.src;
    el.screenImage.src = URL.createObjectURL(new Blob([buffer], { type: "image/jpeg" }));
    if (old.startsWith("blob:")) URL.revokeObjectURL(old);
    state.sentFrameCount += 1;
    el.viewportHud.textContent = `${Number(el.fpsSelect.value).toFixed(1)} FPS · #${state.sentFrameCount} · COORDS 0-1000`;
  }

  async function startAll() {
    if (state.wsStatus !== "offline") {
      endSessionCleanly();
      return;
    }
    if (state.config && !state.config.has_api_key) {
      openWelcome();
      return;
    }
    if (!state.micEnabled) await toggleMic(); // first the permission, then the conversation
    state.startAfterReady = !state.screenStream;
    connectLive();
  }

  function restartFrameLoop() {
    if (state.directScreen) setDirectScreen(true);
    if (state.frameTimer) {
      window.clearInterval(state.frameTimer);
      state.frameTimer = null;
    }
    if (!state.screenStream) {
      el.telFps.textContent = "0.0";
      return;
    }
    const fps = Number(el.fpsSelect.value) || 1;
    const intervalMs = Math.max(250, Math.round(1000 / fps));
    el.telFps.textContent = fps.toFixed(1);
    state.frameTimer = window.setInterval(captureAndSendFrame, intervalMs);
  }

  async function toggleScreenShare() {
    if (state.directScreen) {
      setDirectScreen(false);
      return;
    }
    if (state.screenStream) {
      stopScreenShare();
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getDisplayMedia({
        video: { displaySurface: "monitor", frameRate: { ideal: 4, max: 5 } },
        audio: false,
        monitorTypeSurfaces: "include",
        selfBrowserSurface: "exclude",
      });
      state.screenStream = stream;
      state.screenSurface = stream.getVideoTracks()[0]?.getSettings().displaySurface || "monitor";
      sendScreenSource();
      el.screenVideo.srcObject = stream;
      el.screenVideo.classList.add("active");
      el.viewportEmpty.style.display = "none";
      el.shareScreenBtn.textContent = t("stop_screen");
      el.shareScreenBtn.classList.add("btn-active");

      const track = stream.getVideoTracks()[0];
      if (track) {
        track.addEventListener("ended", () => stopScreenShare());
      }

      restartFrameLoop();
      updateSendFrameButton();
      captureAndSendFrame();
      if (state.screenSurface === "monitor") showToast(t("toast_screen_started"), "ok");
      else showToast(t("toast_not_monitor"), "warn", 9000);
    } catch (err) {
      showToast(t("toast_screen_err", { msg: err.message }), "warn");
    }
  }

  // Video coordinates match the mouse only when the whole monitor is shared: the backend must know.
  function sendScreenSource() {
    if (!state.ws || state.ws.readyState !== WebSocket.OPEN) return;
    state.ws.send(JSON.stringify({ type: "screen_source", surface: state.screenSurface || "monitor" }));
  }

  function stopScreenShare() {
    if (state.frameTimer) {
      window.clearInterval(state.frameTimer);
      state.frameTimer = null;
    }
    if (state.screenStream) {
      state.screenStream.getTracks().forEach((tr) => tr.stop());
      state.screenStream = null;
    }
    el.screenVideo.srcObject = null;
    el.screenVideo.classList.remove("active");
    el.viewportEmpty.style.display = "block";
    el.viewportHud.textContent = "IDLE · COORDS 0-1000";
    el.shareScreenBtn.textContent = t("share_screen");
    el.shareScreenBtn.classList.remove("btn-active");
    el.telFps.textContent = "0.0";
    updateSendFrameButton();
  }

  async function toggleMic() {
    if (state.micEnabled) {
      stopMic();
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
          channelCount: 1,
        },
        video: false,
      });
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      const ctx = new AudioCtx();
      await ctx.audioWorklet.addModule("/static/pcm-worklet.js");

      const source = ctx.createMediaStreamSource(stream);
      const node = new AudioWorkletNode(ctx, "pcm-capture-processor");
      node.port.onmessage = (event) => {
        const { pcm, rms } = event.data || {};
        const pct = Math.min(100, Math.round((rms || 0) * 380));
        el.micMeterFill.style.width = `${pct}%`;
        if (pcm && state.micEnabled && state.wsStatus === "live") {
          sendPrefixedBinary(PREFIX_AUDIO, pcm);
        }
      };
      source.connect(node);

      state.micStream = stream;
      state.micCtx = ctx;
      state.micSource = source;
      state.micNode = node;
      state.micEnabled = true;
      el.micBtn.textContent = t("mic_on");
      el.micBtn.classList.add("btn-active");
      updateSessionControls();
      showToast(t("toast_mic_on"), "ok");
    } catch (err) {
      showToast(t("toast_mic_err", { msg: err.message }), "error");
    }
  }

  // A chat program is about to record a voice message: with our microphone on it would record almost nothing.
  function lendMic() {
    state.micLent = state.micLent || state.micEnabled;
    if (state.micEnabled) stopMic();
    if (state.micLent) el.micBtn.textContent = t("mic_lent");
    if (state.ws && state.ws.readyState === WebSocket.OPEN) state.ws.send(JSON.stringify({ type: "microphone_free" }));
  }

  function giveMicBack() {
    const wasOn = state.micLent;
    state.micLent = false;
    if (wasOn && !state.micEnabled && state.wsStatus === "live") toggleMic();
    else if (!state.micEnabled) el.micBtn.textContent = t("mic_off");
  }

  function stopMic() {
    state.micEnabled = false;
    el.micBtn.textContent = t("mic_off");
    el.micBtn.classList.remove("btn-active");
    el.micMeterFill.style.width = "0%";
    if (state.micNode) {
      try { state.micNode.disconnect(); } catch (_) {}
      state.micNode = null;
    }
    if (state.micSource) {
      try { state.micSource.disconnect(); } catch (_) {}
      state.micSource = null;
    }
    if (state.micCtx) {
      state.micCtx.close().catch(() => {});
      state.micCtx = null;
    }
    if (state.micStream) {
      state.micStream.getTracks().forEach((tr) => tr.stop());
      state.micStream = null;
    }
    updateSessionControls();
  }

  function connectLive() {
    if (state.ws && (state.ws.readyState === WebSocket.OPEN || state.ws.readyState === WebSocket.CONNECTING)) {
      disconnectLive();
      return;
    }
    if (state.config && !state.config.has_api_key) {
      showToast(t("toast_key_needed"), "warn");
      openSettingsModal();
      return;
    }

    ensurePlaybackContext();
    setConnStatus("connecting");
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/live`);
    ws.binaryType = "arraybuffer";
    state.speaking = false;
    state.ws = ws;

    ws.addEventListener("open", () => {
      appendTranscript("sys", t("sys_ws_open"));
    });

    ws.addEventListener("message", (event) => {
      if (event.data instanceof ArrayBuffer) {
        const view = new Uint8Array(event.data);
        if (view.byteLength > 1 && view[0] === PREFIX_AUDIO) {
          enqueuePcm24k(event.data.slice(1));
        } else if (view.byteLength > 1 && view[0] === PREFIX_VIDEO) {
          showDirectFrame(event.data.slice(1));
        }
        return;
      }

      let msg;
      try {
        msg = JSON.parse(event.data);
      } catch (_) {
        return;
      }

      switch (msg.type) {
        case "ready":
          setConnStatus("live");
          appendTranscript("sys", t("sys_live_ready", { model: msg.model, voice: msg.voice }));
          showToast(t("toast_live_ok"), "ok");
          el.modelLabel.textContent = msg.model;
          if (state.screenStream) {
            sendScreenSource();
            captureAndSendFrame(true);
          } else if (state.startAfterReady) {
            setDirectScreen(true);
          }
          state.startAfterReady = false;
          break;
        case "reminder":
          showToast(t("toast_reminder", { text: msg.text }), "warn", 20000);
          break;
        case "resumed":
          appendTranscript("sys", t("sys_resumed"));
          if (state.screenStream) captureAndSendFrame(true);
          break;
        case "model_switched": {
          const text = t("toast_model_switched", { from: msg.from, to: msg.to });
          appendTranscript("sys", text);
          showToast(text, "warn", 9000);
          el.modelLabel.textContent = msg.to;
          break;
        }
        case "emergency_stopped":
          showToast(t("toast_emergency", { n: 1 }), "error");
          disconnectLive();
          break;
        case "microphone":
          if (msg.on) giveMicBack();
          else lendMic();
          break;
        case "warning":
          appendTranscript("sys", msg.message || "");
          break;
        case "transcript":
          appendTranscript(msg.role === "user" ? "user" : "model", msg.text);
          break;
        case "model_text":
          appendTranscript("model", msg.text);
          break;
        case "turn_complete":
          finishSpeech();
          sealTranscriptTurn();
          break;
        case "interrupted":
          flushAudioPlayback();
          sealTranscriptTurn();
          appendTranscript("sys", t("sys_interrupted"));
          break;
        case "approval_request":
          state.approvalQueue.push({
            call_id: msg.call_id,
            tool: msg.tool,
            args: msg.args || {},
            preview_image: msg.preview_image || "",
            resolved: msg.resolved || null,
          });
          renderApprovalBanner();
          upsertToolLog({
            call_id: msg.call_id,
            tool: msg.tool,
            args: msg.args || {},
            status: "pending_approval",
          });
          break;
        case "tool_event":
          if (msg.tool === "work" && msg.status === "running" && !state.toolLogMap.has(msg.call_id)) work.running += 1;
          if (msg.status && msg.status !== "pending_approval") {
            state.approvalQueue = state.approvalQueue.filter((q) => q.call_id !== msg.call_id);
            renderApprovalBanner();
          }
          upsertToolLog(msg);
          break;
        case "approval_closed":
          state.approvalQueue = state.approvalQueue.filter((q) => q.call_id !== msg.call_id);
          renderApprovalBanner();
          upsertToolLog({ call_id: msg.call_id, tool: "work_step", status: msg.approved ? "completed" : "rejected" });
          break;
        case "job_question":
          showToast(t("job_question", { question: msg.question }), "warn", 20000);
          break;
        case "job_ended":
          work.running = Math.max(0, work.running - 1);
          showToast(t(msg.status === "done" ? "job_ended_done" : "job_ended_failed", { task: msg.task.slice(0, 90) }), msg.status === "done" ? "ok" : "warn", 9000);
          if ((msg.origin || "").startsWith("plan:")) break; // its report arrives as the plan says
          appendTranscript("sys", [msg.report, ...(msg.notes || [])].join(" "));
          sealTranscriptTurn();
          break;
        case "plan_ended":
          plans.show(msg);
          break;
        case "safety_mode_updated":
          setSafetyUi(msg.mode);
          break;
        case "error":
          showToast(msg.message || "Live session error.", "error", 7000);
          appendTranscript("sys", t("sys_error", { msg: msg.message || "unknown" }));
          break;
        default:
          break;
      }
    });

    ws.addEventListener("close", (ev) => {
      flushAudioPlayback();
      state.approvalQueue = [];
      renderApprovalBanner();
      setConnStatus("offline");
      state.ws = null;
      if (state.directScreen) setDirectScreen(false);
      if (ev.code === 4001) {
        openSettingsModal();
      }
      appendTranscript("sys", t("sys_closed", { code: ev.code }));
    });

    ws.addEventListener("error", () => {
      showToast(t("toast_ws_err"), "error");
    });
  }

  function disconnectLive() {
    if (state.ws) {
      try { state.ws.close(1000, "client_disconnect"); } catch (_) {}
      state.ws = null;
    }
    flushAudioPlayback();
    setConnStatus("offline");
  }

  function endSessionCleanly() {
    disconnectLive();
    stopScreenShare();
    state.micLent = false;
    stopMic();
    state.approvalQueue = [];
    renderApprovalBanner();
    showToast(t("toast_session_ended"), "ok");
  }

  async function triggerEmergencyStop() {
    flushAudioPlayback();
    state.approvalQueue = [];
    renderApprovalBanner();
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify({ type: "emergency_stop" }));
    }
    try {
      const res = await apiFetch("/api/emergency-stop", { method: "POST" });
      showToast(t("toast_emergency", { n: res.stopped_sessions }), "error");
    } catch (err) {
      showToast(t("toast_emergency_err", { msg: err.message }), "error");
    }
    disconnectLive();
  }

  async function changeSafetyMode(mode) {
    setSafetyUi(mode);
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify({ type: "set_safety_mode", mode }));
    }
    try {
      const updated = await apiFetch("/api/config", {
        method: "POST",
        body: JSON.stringify({ safety_mode: mode }),
      });
      applyStatus(updated);
      showToast(t("toast_safety_set", { mode: mode.toUpperCase() }), "ok");
    } catch (err) {
      showToast(t("toast_safety_err", { msg: err.message }), "error");
    }
  }

  async function switchLanguage(lang) {
    applyLanguage(lang, true);
    try {
      const updated = await apiFetch("/api/config", {
        method: "POST",
        body: JSON.stringify({ language: state.lang }),
      });
      applyStatus(updated);
      showToast(t("toast_lang_set"), "ok");
    } catch (_) {}
  }

  function openWelcome() {
    el.welcomeForm.hidden = false;
    el.welcomeDone.hidden = true;
    el.welcomeError.textContent = "";
    el.welcomeModal.classList.add("open");
    document.getElementById("welcomeKeyLink").focus();
  }

  async function submitWelcome(ev) {
    ev.preventDefault();
    el.welcomeError.textContent = "";
    el.welcomeSaveBtn.disabled = true;
    el.welcomeSaveBtn.textContent = t("welcome_checking");
    try {
      const res = await apiFetch("/api/check-key", { method: "POST", body: JSON.stringify({ key: el.welcomeKey.value }) });
      if (res.ok) {
        el.welcomeKey.value = "";
        el.welcomeForm.hidden = true;
        el.welcomeDone.hidden = false;
        await refreshStatus();
      } else {
        el.welcomeError.textContent = t(`welcome_err_${res.reason}`);
      }
    } catch (err) {
      el.welcomeError.textContent = err.message;
    } finally {
      el.welcomeSaveBtn.disabled = false;
      el.welcomeSaveBtn.textContent = t("welcome_save");
    }
  }

  function openSettingsModal() {
    work.load();
    work.loadServers().catch(() => {});
    state.lastFocusBeforeModal = document.activeElement;
    el.cfgApiKey.value = "";
    el.cfgApiKey.type = "password";
    el.toggleKeyBtn.textContent = t("show");
    el.settingsModal.classList.add("open");
    phone.render();
    phone.follow();
    ["planSaid", "calSaid", "mailSaid"].forEach((id) => plans.say(id));
    work.el("mailPassword").value = "";
    plans.load().then(plans.follow);
    el.cfgApiKey.focus();
    apiFetch("/api/memory").then((data) => { el.cfgMemory.value = (data.notes || []).join("\n"); }).catch(() => {});
  }

  function closeSettingsModal() {
    el.settingsModal.classList.remove("open");
    if (state.lastFocusBeforeModal && typeof state.lastFocusBeforeModal.focus === "function") {
      state.lastFocusBeforeModal.focus();
    }
  }

  // Skills & Learning Modal
  function renderSkillsList() {
    el.skillsList.innerHTML = "";
    if (!state.skills.length) {
      const empty = document.createElement("div");
      empty.className = "empty-cell";
      empty.textContent = t("skills_empty");
      el.skillsList.appendChild(empty);
      return;
    }
    state.skills.forEach((s) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "skill-item" + (s.slug === state.selectedSkillSlug ? " active" : "");
      const title = document.createElement("span");
      title.className = "skill-item-title";
      title.textContent = s.name;
      const meta = document.createElement("span");
      meta.className = "skill-item-meta mono";
      meta.textContent = `${s.mode} · ${s.slug}`;
      btn.append(title, meta);
      btn.addEventListener("click", () => loadSkillDetail(s.slug));
      el.skillsList.appendChild(btn);
    });
  }

  function clearSkillEditor() {
    state.selectedSkillSlug = null;
    el.skillNameInput.value = "";
    el.skillModeSelect.value = "hybrid";
    el.skillDescInput.value = "";
    el.skillBodyInput.value = "";
    el.deleteSkillBtn.disabled = true;
    renderSkillsList();
  }

  async function loadSkills() {
    try {
      const data = await apiFetch("/api/skills");
      state.skills = data.skills || [];
      updateRecUi(data.recorder || { recording: false, event_count: 0 });
      if (state.recording && !state.recPollTimer) startRecPolling();
      renderSkillsList();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadSkillDetail(slug) {
    try {
      const s = await apiFetch(`/api/skills/${encodeURIComponent(slug)}`);
      state.selectedSkillSlug = s.slug;
      el.skillNameInput.value = s.name || "";
      el.skillModeSelect.value = s.mode || "hybrid";
      el.skillDescInput.value = s.description || "";
      el.skillBodyInput.value = s.body || "";
      el.deleteSkillBtn.disabled = false;
      renderSkillsList();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function updateRecUi(rec) {
    state.recording = Boolean(rec && rec.recording);
    el.recToggleBtn.textContent = state.recording ? t("rec_stop") : t("rec_start");
    el.recToggleBtn.className = state.recording ? "btn btn-danger" : "btn btn-accent";
    if (state.recording) {
      el.recStatusBadge.className = "badge badge-danger tabular";
      el.recStatusBadge.textContent = `REC · ${rec.event_count || 0} ev`;
      el.openSkillsBtn.classList.add("btn-danger-outline");
    } else {
      el.recStatusBadge.className = "badge tabular";
      el.recStatusBadge.textContent = "IDLE";
      el.openSkillsBtn.classList.remove("btn-danger-outline");
    }
  }

  function startRecPolling() {
    if (state.recPollTimer) window.clearInterval(state.recPollTimer);
    state.recPollTimer = window.setInterval(async () => {
      if (!state.recording) {
        window.clearInterval(state.recPollTimer);
        state.recPollTimer = null;
        return;
      }
      try {
        const st = await apiFetch("/api/skills/record/status");
        updateRecUi(st);
      } catch (_) {}
    }, 1000);
  }

  async function toggleRecording() {
    el.recToggleBtn.disabled = true;
    try {
      if (!state.recording) {
        const goal = el.recGoalInput.value.trim();
        const st = await apiFetch("/api/skills/record/start", {
          method: "POST",
          body: JSON.stringify({ goal }),
        });
        updateRecUi(st);
        startRecPolling();
        showToast(t("toast_rec_started"), "ok", 6000);
      } else {
        const goal = el.recGoalInput.value.trim();
        const res = await apiFetch("/api/skills/record/stop", {
          method: "POST",
          body: JSON.stringify({ name: goal.length <= 48 ? goal : "", goal, save: true }),
        });
        if (res.warning) showToast(res.warning, "warn", 9000);
        updateRecUi({ recording: false, event_count: 0 });
        await loadSkills();
        if (res.skill && res.skill.slug) {
          await loadSkillDetail(res.skill.slug);
          showToast(t("toast_rec_saved", { name: res.skill.name }), "ok", 5500);
        }
      }
    } catch (err) {
      showToast(err.message, "error");
      await loadSkills(); // re-sync the button: the recorder may already have stopped
    } finally {
      el.recToggleBtn.disabled = false;
    }
  }

  function openSkillsModal() {
    state.lastFocusBeforeModal = document.activeElement;
    el.skillsModal.classList.add("open");
    loadSkills();
    el.recGoalInput.focus();
  }

  function closeSkillsModal() {
    el.skillsModal.classList.remove("open");
    if (state.lastFocusBeforeModal && typeof state.lastFocusBeforeModal.focus === "function") {
      state.lastFocusBeforeModal.focus();
    }
  }

  function trapModalFocus(ev) {
    if (!el.settingsModal.classList.contains("open") || ev.key !== "Tab") return;
    const focusables = el.settingsModal.querySelectorAll(
      "button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea, a[href]"
    );
    if (focusables.length === 0) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (ev.shiftKey && document.activeElement === first) {
      ev.preventDefault();
      last.focus();
    } else if (!ev.shiftKey && document.activeElement === last) {
      ev.preventDefault();
      first.focus();
    }
  }

  // Event bindings
  el.themeSelect.addEventListener("change", () => applyTheme(el.themeSelect.value));

  el.langBtns.forEach((btn) => {
    btn.addEventListener("click", () => switchLanguage(btn.dataset.langTarget));
  });

  el.safetySelect.addEventListener("change", () => changeSafetyMode(el.safetySelect.value));
  el.startAllBtn.addEventListener("click", startAll);
  el.welcomeForm.addEventListener("submit", submitWelcome);
  document.addEventListener("click", (ev) => {
    const link = ev.target.closest && ev.target.closest('a[href^="https://aistudio.google.com"]');
    if (!link) return;
    ev.preventDefault();
    apiFetch("/api/open-key-page", { method: "POST" }).catch(() => window.open(link.href, "_blank", "noopener"));
  });
  ["welcomeSkipBtn", "welcomeCloseBtn"].forEach((id) => {
    document.getElementById(id).addEventListener("click", () => {
      el.welcomeModal.classList.remove("open");
      const box = work.el("welcomeAgy");
      if (id === "welcomeCloseBtn" && box.checked) {
        box.checked = false;
        work.install();
      }
    });
  });
  document.getElementById("welcomeExtBtn").addEventListener("click", () => {
    apiFetch("/api/open-folder", { method: "POST", body: JSON.stringify({ what: "extension" }) }).catch((err) => showToast(err.message, "error"));
  });
  el.connectBtn.addEventListener("click", connectLive);
  el.cfgSpeed.addEventListener("input", () => setSpeed(Number(el.cfgSpeed.value)));
  el.playVoiceBtn.addEventListener("click", async () => {
    if (state.voiceSample) state.voiceSample.pause();
    state.voiceSample = new Audio(`/static/voices/${encodeURIComponent(el.cfgVoice.value)}.wav`);
    state.voiceSample.preservesPitch = true;
    state.voiceSample.playbackRate = state.speech.rate;
    await state.voiceSample.play().catch(() => {});
  });
  el.openLogsBtn.addEventListener("click", () => {
    apiFetch("/api/open-folder", { method: "POST", body: JSON.stringify({ what: "logs" }) }).catch((err) => showToast(err.message, "error"));
  });
  el.shareScreenBtn.addEventListener("click", toggleScreenShare);
  el.sendFrameBtn.addEventListener("click", () => captureAndSendFrame(true));
  el.launchCdpBtn.addEventListener("click", async () => {
    el.launchCdpBtn.disabled = true;
    try {
      const res = await apiFetch("/api/browser/launch-debug", { method: "POST" });
      showToast(t("toast_cdp_launched", { port: res.port || 9222 }), "ok", 5000);
      window.setTimeout(refreshStatus, 1800);
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      el.launchCdpBtn.disabled = false;
    }
  });
  el.micBtn.addEventListener("click", toggleMic);
  el.fpsSelect.addEventListener("change", restartFrameLoop);
  el.gridToggleBtn.addEventListener("click", () => {
    state.gridEnabled = !state.gridEnabled;
    localStorage.setItem(GRID_STORAGE_KEY, state.gridEnabled ? "1" : "0");
    updateGridButtonUi();
    if (state.directScreen) setDirectScreen(true);
    if (state.screenStream && state.wsStatus === "live") captureAndSendFrame();
  });
  el.endSessionBtn.addEventListener("click", endSessionCleanly);
  el.emergencyStopBtn.addEventListener("click", triggerEmergencyStop);
  el.approveBtn.addEventListener("click", () => sendApprovalDecision(true));
  el.rejectBtn.addEventListener("click", () => sendApprovalDecision(false));

  el.clearTranscriptBtn.addEventListener("click", () => {
    el.transcriptLog.innerHTML = "";
  });

  el.clearLogBtn.addEventListener("click", () => {
    state.toolLogs = [];
    state.toolLogMap.clear();
    state.selectedCallId = null;
    renderToolTable();
    el.detailTitle.textContent = t("detail_title");
    el.detailStatus.textContent = "--";
    el.detailContent.textContent = t("log_cleared");
  });

  el.testDesktopBtn.addEventListener("click", async () => {
    try {
      const info = await apiFetch("/api/desktop/test-info", { method: "POST" });
      el.telScreen.textContent = `${info.width}x${info.height}`;
      el.detailTitle.textContent = "Desktop DPI Check";
      el.detailStatus.textContent = "OK";
      el.detailContent.textContent = JSON.stringify(info, null, 2);
      showToast(t("toast_dpi_ok", { w: info.width, h: info.height }), "ok");
    } catch (err) {
      showToast(t("toast_dpi_err", { msg: err.message }), "error");
    }
  });

  el.textForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const text = el.textInput.value.trim();
    if (!text || !state.ws || state.ws.readyState !== WebSocket.OPEN) return;
    state.ws.send(JSON.stringify({ type: "text", text }));
    sealTranscriptTurn();
    appendTranscript("user", text);
    sealTranscriptTurn();
    el.textInput.value = "";
  });

  el.openSettingsBtn.addEventListener("click", openSettingsModal);
  el.openSkillsBtn.addEventListener("click", openSkillsModal);
  el.closeSkillsBtn.addEventListener("click", closeSkillsModal);
  el.skillsModal.addEventListener("click", (ev) => {
    if (ev.target === el.skillsModal) closeSkillsModal();
  });
  el.recToggleBtn.addEventListener("click", toggleRecording);
  el.newSkillBtn.addEventListener("click", clearSkillEditor);

  el.skillEditorForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    el.saveSkillBtn.disabled = true;
    try {
      const saved = await apiFetch("/api/skills", {
        method: "POST",
        body: JSON.stringify({
          name: el.skillNameInput.value.trim(),
          description: el.skillDescInput.value.trim(),
          content: el.skillBodyInput.value,
          mode: el.skillModeSelect.value,
          previous_slug: state.selectedSkillSlug || "",
        }),
      });
      await loadSkills();
      await loadSkillDetail(saved.slug);
      showToast(t("toast_skill_saved", { name: saved.name }), "ok");
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      el.saveSkillBtn.disabled = false;
    }
  });

  el.deleteSkillBtn.addEventListener("click", async () => {
    if (!state.selectedSkillSlug) return;
    el.deleteSkillBtn.disabled = true;
    try {
      await apiFetch(`/api/skills/${encodeURIComponent(state.selectedSkillSlug)}`, { method: "DELETE" });
      clearSkillEditor();
      await loadSkills();
      showToast(t("toast_skill_deleted"), "ok");
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // PWA Install & Service Worker
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }

  window.addEventListener("beforeinstallprompt", (ev) => {
    ev.preventDefault();
    state.deferredInstallPrompt = ev;
    el.installAppBtn.style.display = "inline-flex";
  });

  window.addEventListener("appinstalled", () => {
    state.deferredInstallPrompt = null;
    el.installAppBtn.style.display = "none";
  });

  el.installAppBtn.addEventListener("click", async () => {
    if (!state.deferredInstallPrompt) return;
    state.deferredInstallPrompt.prompt();
    await state.deferredInstallPrompt.userChoice.catch(() => {});
    state.deferredInstallPrompt = null;
    el.installAppBtn.style.display = "none";
  });
  el.closeSettingsBtn.addEventListener("click", closeSettingsModal);
  el.cancelSettingsBtn.addEventListener("click", closeSettingsModal);
  el.settingsModal.addEventListener("click", (ev) => {
    if (ev.target === el.settingsModal) closeSettingsModal();
  });

  el.toggleKeyBtn.addEventListener("click", () => {
    const isPwd = el.cfgApiKey.type === "password";
    el.cfgApiKey.type = isPwd ? "text" : "password";
    el.toggleKeyBtn.textContent = isPwd ? t("hide") : t("show");
  });

  el.refreshModelsBtn.addEventListener("click", async () => {
    el.refreshModelsBtn.disabled = true;
    try {
      const data = await apiFetch("/api/models");
      populateModelSuggestions(data.models || []);
      showToast(t("toast_models_ok", { n: (data.models || []).length }), "ok");
    } catch (err) {
      showToast(t("toast_models_err", { msg: err.message }), "error");
    } finally {
      el.refreshModelsBtn.disabled = false;
    }
  });

  el.settingsForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    el.saveSettingsBtn.disabled = true;
    try {
      const payload = {
        gemini_live_model: el.cfgModel.value.trim() || "auto",
        speech_speed: Number(el.cfgSpeed.value),
        gemini_voice: el.cfgVoice.value,
        language: state.lang,
        agy_workspace: el.cfgWorkspace.value.trim(),
        always_antigravity: work.el("cfgAlwaysAgy").checked,
        agy_model: work.el("cfgAgyModel").value,
        agy_effort: work.el("cfgAgyEffort").value,
        silent_mode: work.el("cfgSilent").checked,
        autostart: work.el("cfgAutostart").checked,
        keep_awake: work.el("cfgAwake").checked,
        safety_mode: el.cfgSafety.value,
      };
      const apiKey = el.cfgApiKey.value.trim();
      if (apiKey) payload.gemini_api_key = apiKey;

      if (!(await work.saveServers())) return;
      const updated = await apiFetch("/api/config", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      await apiFetch("/api/memory", { method: "POST", body: JSON.stringify({ text: el.cfgMemory.value }) });
      applyStatus(updated);
      closeSettingsModal();
      showToast(t("toast_saved"), "ok");
    } catch (err) {
      showToast(t("toast_save_err", { msg: err.message }), "error");
    } finally {
      el.saveSettingsBtn.disabled = false;
    }
  });

  document.addEventListener("keydown", (ev) => {
    trapModalFocus(ev);

    if (ev.shiftKey && ev.key === "Escape") {
      ev.preventDefault();
      triggerEmergencyStop();
      return;
    }

    if (el.settingsModal.classList.contains("open")) {
      if (ev.key === "Escape") {
        ev.preventDefault();
        closeSettingsModal();
      }
      return;
    }

    if (el.skillsModal.classList.contains("open")) {
      if (ev.key === "Escape") {
        ev.preventDefault();
        closeSkillsModal();
      }
      return;
    }

    const activeTag = (document.activeElement && document.activeElement.tagName) || "";
    const isTyping = activeTag === "INPUT" || activeTag === "TEXTAREA" || activeTag === "SELECT";

    // A focused button handles Enter by itself: never turn "Reject + Enter" into an approval.
    const onButton = activeTag === "BUTTON" && ev.key === "Enter" && el.approvalBanner.contains(document.activeElement);
    if (!isTyping && !onButton && state.approvalQueue.length > 0) {
      if (ev.key === "Enter") {
        ev.preventDefault();
        sendApprovalDecision(true);
      } else if (ev.key === "Escape") {
        ev.preventDefault();
        sendApprovalDecision(false);
      }
    }
  });

  // Updates

  function renderUpdate() {
    const info = update.info || {};
    const busy = info.phase === "downloading" || info.phase === "installing";
    const key = busy ? `update_${info.phase}` : info.phase === "error" ? `update_failed_${info.reason}` : info.automatic ? "update_found" : "update_found_source";
    upd("updateBar").hidden = !info.available || (update.later && !busy);
    upd("updateText").textContent = info.available ? t(key, { v: info.available }) : "";
    upd("updateProgress").hidden = !busy;
    upd("updateProgress").firstElementChild.style.width = `${info.percent || 0}%`;
    upd("updateBtn").hidden = busy || !info.automatic;
    upd("updateNewsBtn").hidden = upd("updateLaterBtn").hidden = busy;
  }

  async function checkUpdate(force) {
    try {
      const info = await apiFetch(`/api/update${force ? "?force=true" : ""}`);
      if (force) {
        update.later = false;
        if (!info.reachable) showToast(t("update_unreachable"), "warn");
        else if (!info.available) showToast(t("update_none", { v: info.current }));
      }
      update.info = info;
      renderUpdate();
    } catch (_) { /* server restarting */ }
  }

  upd("updateLaterBtn").addEventListener("click", () => { update.later = true; renderUpdate(); });
  upd("updateNewsBtn").addEventListener("click", () => { apiFetch("/api/update/page", { method: "POST" }).catch(() => {}); });
  upd("checkUpdateBtn").addEventListener("click", () => checkUpdate(true));
  upd("updateBtn").addEventListener("click", async () => {
    try {
      update.info = await apiFetch("/api/update/install", { method: "POST" });
      renderUpdate();
      while (update.info.phase === "downloading") {
        await new Promise((ok) => setTimeout(ok, 400));
        update.info = await apiFetch("/api/update?progress=true");
        renderUpdate();
      }
      if (update.info.phase === "installing") disconnectLive();
    } catch (_) { /* the program is closing */ }
  });

  // Init
  applyTheme(localStorage.getItem(THEME_STORAGE_KEY) || "system");
  applyLanguage(state.lang, false);
  updateSessionControls();
  refreshStatus().catch(() => {}).then(() => apiFetch("/api/update/result")).then((r) => {
    if (r && r.version) showToast(t(r.ok ? "update_done" : "update_not_done", { v: r.version }), r.ok ? "ok" : "warn", 9000);
  }).catch(() => {});
  window.setTimeout(() => checkUpdate(false), 3000);
  window.setInterval(() => { if (!update.info || !["downloading", "installing"].includes(update.info.phase)) checkUpdate(false); }, 4 * 3600 * 1000);
  window.setInterval(async () => {
    if (document.hidden) return;
    try {
      const status = await apiFetch("/api/status");
      warnOldExtension(status);
      el.telExt.textContent = status.extension && status.extension.connected ? "ON" : "OFF";
      el.telCdp.textContent = status.cdp && status.cdp.available ? `:${status.cdp_port || 9222}` : "OFF";
    } catch (_) { /* server restarting */ }
  }, 10000);
})();
