"""A pure, bounded command language shared by typed, hands-free and dictation routes."""

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class Intent:
    verb: str
    app: str = ""
    value: str = ""
    uncertain: bool = False

    @property
    def action(self):
        return self.verb not in (
            "question",
            "clarify",
            "help",
            "check",
            "cancel",
            "stop",
            "mute",
            "explain",
            "list",
            "unknown",
        )


NAMES = {
    "codex": (
        "codex",
        "code x",
        "code ex",
        "codecs",
        "codecks",
        "kodeks",
        "kodex",
        "openai codex",
        "open ai codex",
    ),
    "chatgpt": ("chatgpt", "chat gpt", "chat g p t"),
    "chrome": (
        "chrome",
        "google chrome",
        "googlechrome",
        "chrome browser",
        "google chrome browser",
    ),
    "edge": ("edge", "microsoft edge", "edge browser"),
    "firefox": ("firefox", "mozilla firefox"),
    "calculator": ("calc", "calculator", "windows calculator", "calculate or"),
    "notepad": ("note pad", "notepad", "windows notepad"),
    "paint": ("ms paint", "microsoft paint", "paint"),
    "youtube": ("youtube", "you tube", "youtube player", "youtube video"),
    "explorer": ("file explorer", "windows explorer"),
    "vscode": ("visual studio code", "vs code", "vscode"),
}
ALIASES = {item: k for k, values in NAMES.items() for item in values}
APPS = "(?:" + "|".join(re.escape(a) for a in sorted(ALIASES, key=len, reverse=True)) + ")"
NAV = {"tab", "left", "right", "up", "down", "home", "end", "page up", "page down"}
FILL = re.compile(
    r"^(?:(?:hey[, ]+|okay[, ]+|ok[, ]+|hello[, ]+)?(?:kite|kyte)|come on|c['’]?mon|uh+|um+|well|so|like|now is it|is it|now|okay|ok|hey|please|would you mind|can you|could you|would you|will you|go ahead and|i want you to|i need you to|i(?:'d| would) like you to|i (?:said|meant|asked you to)|just|kindly|and then|then)\b[ ,.:;!?—-]+",
    re.I,
)
EDIT = r"(?:text ?(?:box|field|area|input)|message ?box|input(?: box| field| area)?|message field|chat(?: box| field| input| bar)?|composer|message area|prompt(?: box| field| bar)?|typing area|place where i type|where i type)"
CODEX = r"(?:open ?ai )?(?:codex|code x|code ex|codecs|kodeks|kodex|codecks)"
CODEX_FIELD = rf"(?:(?:the |my )?{CODEX}(?: s)?(?: {EDIT})?|(?:the |my )?{EDIT} (?:of|on|for|in|inside) (?:the )?{CODEX})"
NOTE_FIELD = rf"(?:the |my )?(?:note ?pad(?: window| editor)?|{EDIT} (?:in|on) note ?pad)"
ANY_FIELD = rf"(?:{CODEX_FIELD}|{NOTE_FIELD})"
TAB_PLACE = r"(?:the |my )?(?:google )?chrome(?: browser| window)?"
CURRENT = (
    r"(?:(?:the|this|current|active|my|selected|currently|open|browser|google|chrome|one|single) )*"
)
PREP = r"(?:in|on|into|to|inside|at|within)"
CONTROL_RE = r"^(?:click|tap|press|type|write|dictate|select|point|move|focus|put|enter|scroll|open|launch|choose|start|show|set|fill|switch|bring|minimi[zs]e|maximi[zs]e|restore|calculate|exit|leave|close|go to|place)\b"
DENY = re.compile(
    r"\b(?:not|never|don t|didn t|dont|instead of|cancel|shouldn t|without|do not|except|should i)\b"
)


def norm(text):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", str(text)).casefold()))


def simplify(text):
    s = str(text).strip().replace("“", '"').replace("”", '"')
    for _ in range(10):
        m = FILL.match(s)
        if not m:
            break
        if norm(m[0]) in ("is it", "now is it") and not re.match(CONTROL_RE, s[m.end() :], re.I):
            break
        s = s[m.end() :]
    s = re.sub(
        r"^(click|tap|type|write|press|open|close|select)(?:\s*[,!.:]\s*|\s+)(?:\1\b[,\s]+)*",
        r"\1 ",
        s,
        flags=re.I,
    )
    s = re.sub(
        r"^(opening|launching|minimizing|typing|clicking)\b",
        lambda m: {
            "opening": "open",
            "launching": "launch",
            "minimizing": "minimize",
            "typing": "type",
            "clicking": "click",
        }[m[1].lower()],
        s,
        flags=re.I,
    )
    return s.strip()


def literal(value):
    v = value.strip()
    if v.startswith('"') and v.rstrip(" .!?").endswith('"') and len(v.rstrip(" .!?")) >= 2:
        return v.rstrip(" .!?")[1:-1]
    return v


def app_name(s):
    name = norm(s)
    name = re.sub(r"^(?:the |a |my |default )+", "", name)
    return ALIASES.get(re.sub(r"(?: (?:app|application|window))+$", "", name), "")


def label(s):
    return re.sub(r"^(?:the|a|on|at|to)\s+", "", s, flags=re.I).strip(' ,.!?"')


def incomplete(text):
    s = norm(simplify(text))
    return s in {
        "open",
        "open up",
        "open google",
        "launch",
        "type",
        "click",
        "click the",
        "click on",
        "click on the",
        "switch to",
        "scroll",
        "exit full",
        "minimize the",
        "press",
        "can you",
        "could you",
        "please",
        "focus the",
    } or bool(re.search(r"\b(?:and then|followed by|into the|and click|and type|and|then)$", s))


def direct(text):
    s = simplify(text)
    q = norm(s)
    if q in ("stop", "stop all", "stop everything", "disconnect", "stop kite"):
        return Intent("stop")
    if q in (
        "cancel",
        "abort",
        "wait",
        "no",
        "no thanks",
        "never mind",
        "nevermind",
        "cancel that",
        "cancel action",
    ):
        return Intent("cancel")
    if q in (
        "yes",
        "confirm",
        "confirm that",
        "allow plan",
        "allow once",
        "go ahead",
        "yes do it",
        "do it",
        "yes close it",
        "yes close the tab",
    ):
        return Intent("yes")
    if q in ("stop listening", "pause mic", "mute microphone", "pause listening"):
        return Intent("mute")
    if q in (
        "enable replies",
        "turn on voice",
        "unmute",
        "talk to me",
        "start talking",
    ):
        return Intent("sound", value="on")
    if q in ("mute", "mute replies", "stop talking", "quiet", "be quiet"):
        return Intent("sound", value="off")
    if q in (
        "hello",
        "hi",
        "hello kite",
        "hey kite",
        "kite",
        "hear me",
        "hear me now",
        "mic check",
        "check microphone",
        "test microphone",
        "are you listening",
        "are you there",
        "can you hear me",
        "hello can you hear me",
    ):
        return Intent("check")
    if q in ("help", "how does this work", "what can you do", "show help"):
        return Intent("help")
    if q in (
        "follow",
        "follow screen",
        "follow my apps",
        "follow my screen",
        "unpin",
        "unpin window",
        "use current window",
    ):
        return Intent("follow")
    if q in (
        "show numbers",
        "number controls",
        "show labels",
        "number the buttons",
        "number the screen",
    ):
        return Intent("labels", value="show")
    if q in ("hide numbers", "hide labels", "clear labels"):
        return Intent("labels", value="hide")
    if q in ("mini mode", "hide kite", "minimize kite", "shrink kite", "compact mode"):
        return Intent("compact")
    if q in ("show kite", "expand kite", "restore kite", "show controls", "open kite"):
        return Intent("expand")
    if q in (
        "pin window",
        "show windows",
        "show apps",
        "list windows",
        "choose window",
        "list apps",
        "pin an app",
    ):
        return Intent("list")
    if q in ("pin this window", "stay with this app", "pin this app"):
        return Intent("pin")
    if not q:
        return Intent("unknown")
    # Treat a payload as text, even if it contains other command verbs.
    m = re.match(r"^(?:type|write|dictate|enter(?: (?:the )?text)?|put|input)\b[\s,.:]*(.*)$", s, re.I)
    if m:
        text = m[1].strip()
        n = re.sub(r" (?:for me|please|for me please)$", "", norm(text))
        target = re.fullmatch(
            rf"(?:(?:it|this|that|something|some text|the text|a message|my message|what i say) )?(?:{PREP} )?({ANY_FIELD})",
            n,
        )
        if target:
            return Intent("dictate", "codex" if re.search(CODEX, target[1]) else "notepad")
        if re.fullmatch(
            rf"(?:(?:it|this|that|something|the text) )?(?:{PREP} )?(?:the |this )?{EDIT}",
            n,
        ):
            return Intent("dictate")
        m = re.fullmatch(
            rf"(?:(?:it|this|that|a message) )?(?:{PREP} )?({ANY_FIELD})\b(?:\s*[:,]\s*|\s+)(?:(?:and say|saying|that says|and write|and type)\s+)?(.+)",
            text,
            flags=re.I,
        )
        if m and norm(m[2]) not in ("", "it", "that", "this", "please"):
            return Intent("type", "codex" if re.search(CODEX, norm(m[1])) else "notepad", literal(m[2]))
        m = re.fullmatch(
            rf"(.+?)\s+{PREP}\s+({ANY_FIELD})(?:,? (?:for me|please|for me please))?[.,?!]*",
            text,
            flags=re.I,
        )
        if m:
            app = "codex" if re.search(CODEX, m[2], re.I) else "notepad"
            return Intent("type", app, literal(m[1]))
        if not text or n in (
            "it",
            "this",
            "that",
            "something",
            "here",
            "it here",
            "a message",
            "a note",
            "the following",
            "what i say",
        ):
            return Intent("dictate")
        return Intent("type", value=literal(text))
    if DENY.search(q) and re.match(r"^(?:why|what|how|where|when|is|are|does)\b", q):
        return Intent("question", value=s)
    if DENY.search(q):
        return Intent("unknown")
    q = re.sub(
        r"(?: (?:please|for me|right now|thanks|now|again|on my laptop|on my computer))+$",
        "",
        q,
    )
    if re.fullmatch(
        rf"(?:click|tap|press|focus|select|go|place (?:the |my )?cursor|move (?:the |my )?cursor)(?: {PREP})? {CODEX_FIELD}",
        q,
    ):
        return Intent("focus", "codex")
    if re.fullmatch(rf"(?:click|focus|select|tap|press|go)(?: {PREP})? (?:this |the |my )?{EDIT}", q):
        return Intent("focus")
    # The browser verb is distinct from closing the entire application.
    m = re.fullmatch(
        rf"(?:close|dismiss|shut|remove) {CURRENT}(tab|tap|tub|bar)(?: (?:on|in|of|from|for) {TAB_PLACE})?",
        q,
    )
    if m:
        return Intent("close_tab", "chrome", uncertain=m[1] != "tab")
    if (
        re.fullmatch(
            rf"(?:open|create|start|launch|make) (?:a )?new (?:google )?(?:chrome )?tab(?: (?:in|on) {TAB_PLACE})?",
            q,
        )
        or q == "new tab"
    ):
        return Intent("new_tab", "chrome")
    m = re.fullmatch(
        rf"(?:go to |switch to |select |show |activate )?(?:the )?(next|previous|last) (?:chrome )?tab(?: (?:on|in) {TAB_PLACE})?",
        q,
    )
    if m:
        return Intent("tab", "chrome", m[1])
    m = re.fullmatch(r"(?:switch to |go to |select )?(?:chrome )?tab (?:number )?(\d+)", q)
    if m:
        return Intent("tab", "chrome", m[1])
    full = re.sub(r"\bfull screen(?: mode)?\b|\bfullscreen mode\b", "fullscreen", q)
    if re.fullmatch(
        r"(?:exit|leave|quit|disable|close|get out of|go out of|come out of|turn off|stop|escape) (?:the )?(?:(?:you ?tube|your tube)(?: s| video)? )?(?:video )?fullscreen(?: (?:on|in|from|for|of) (?:the )?(?:you ?tube|your tube|google chrome|chrome)(?: video| app| player)?)?",
        full,
    ) or re.fullmatch(
        r"(?:take|get|bring) (?:the )?(?:you ?tube|video) out of (?:the )?fullscreen",
        full,
    ):
        return Intent(
            "leave_full",
            "youtube"
            if re.search(r"you ?tube|your tube", full)
            else "chrome"
            if "chrome" in full
            else "",
        )
    if re.match(r"^(?:close|shut|dismiss|remove)\b", q):
        return Intent(
            "clarify",
            value="I only close one selected Chrome tab. Say “Close the current tab in Chrome”.",
        )
    m = re.fullmatch(r"(minimi[zs]e|maximi[zs]e|restore|hide)(?: (.+))?", q)
    if m:
        name = m[2] or ""
        app = app_name(name)
        if not app and name not in (
            "",
            "it",
            "this",
            "that",
            "the window",
            "the app",
            "this app",
            "current app",
            "current window",
            "this window",
            "the current window",
            "the active window",
            "the current app",
            "active window",
        ):
            return Intent(
                "clarify",
                value="Please name one open app, for example “Minimize Codex”.",
            )
        return Intent("minimize" if m[1] == "hide" else m[1].replace("se", "ze"), app)
    m = re.fullmatch(
        r"(?:open(?: up)?|bring (?:up|back)|launch|pull up|start(?: up)?|fire up|switch (?:to|over to)|use|go to|take me to|show(?: me)?|run|select window|focus on) (.+)",
        q,
    )
    if m or q in ("calculator", "notepad", "google chrome", "chrome"):
        dest = m[1] if m else q
        dest = re.sub(r"^(?:my |a |the |windows |an |default )+", "", dest)
        if key := app_name(dest):
            return Intent("open", key)
        if re.match(r"^(?:open|launch|bring up|switch to|start)\b", q):
            return Intent(
                "clarify",
                value="Name one app to open. I can switch to an open window or start a supported browser, Notepad, Paint or Calculator.",
            )
    if q in (
        "scroll down",
        "scroll up",
        "scroll down a bit",
        "scroll up a bit",
        "scroll down please",
        "scroll up please",
    ):
        return Intent("scroll", value=q.split()[1])
    if q.removeprefix("press ").removesuffix(" key") in NAV:
        return Intent("key", value=q.removeprefix("press ").removesuffix(" key"))
    if re.match(r"^(?:calculate|compute|what is|what s|work out)\s", q) and re.search(
        r"\d\s*(?:[+*/×÷-]|x)\s*\d|\b(?:plus|minus|divided|times|multiplied|multiply)\b", s.lower()
    ):
        return Intent("calculate", "calculator", s)
    if re.match(
        r"^(?:what|why|how|which|who|where|is |are |do you|does|show me|tell|describe|read|summari[sz]e|explain|see|look at|help me|find out|analy[zs]e)\b",
        q,
    ):
        return Intent("question", value=s)
    m = re.match(
        r"^(click|tap|choose|select|press|point to|hover over|move to|move the (?:pointer|cursor|mouse) to|highlight|find)\s+(.+)",
        s,
        re.I,
    )
    if m:
        arg = label(m[2])
        if not arg or norm(arg) in ("it", "this", "here", "there", "that"):
            return Intent("unknown")
        return Intent(
            "click" if m[1].casefold() in ("click", "tap", "choose", "select", "press") else "point",
            value=arg,
        )
    return Intent("unknown")


def parse(text):
    """Build one complete request. Never silently execute a recognized prefix."""
    if not text.strip() or len(text) > 1500:
        return [Intent("unknown")]
    if re.match(r"^(?:type|enter|write|dictate|put|input)\b", simplify(text), re.I):
        return [direct(text)]
    # Consume separators only before another explicit action. Preserve quoted text.
    split = re.compile(
        r"(?:\s*[,;.!]\s*|\s+(?:(?:and )?then|and|followed by)\s+)(?:(?:and )?then |and )?(?=(?:click|type|write|scroll|press|focus|tap|point to|open|calculate|compute|select|move to|enter|dictate)\b)",
        re.I,
    )
    parts = []
    start = 0
    for m in split.finditer(text):
        if text[: m.start()].count('"') % 2 or text[: m.start()].count("“") > text[: m.start()].count(
            "”"
        ):
            continue
        prefix = simplify(text[start : m.start()])
        nextword = text[m.end() :].split(" ", 1)[0].casefold()
        if not prefix or norm(prefix) in ("type", "open", "press", "click", nextword):
            continue
        if not re.match(CONTROL_RE, prefix, re.I):
            continue
        if (
            re.match(r"^(type|write|dictate|enter)\b", prefix, re.I)
            and '"' not in prefix
            and "then" not in m[0].lower()
        ):
            continue
        parts.append(text[start : m.start()])
        start = m.end()
    parts.append(text[start:])
    result = [direct(part) for part in parts]
    if (
        len(result) == 2
        and result[0].verb == "focus"
        and result[1].verb == "dictate"
        and not result[1].app
    ):
        return [Intent("dictate", result[0].app)]
    if len(result) > 12 or (
        len(result) > 1
        and any(
            cmd.verb
            in (
                "close_tab",
                "unknown",
                "clarify",
                "dictate",
                "cancel",
                "stop",
                "yes",
                "question",
                "mute",
            )
            for cmd in result
        )
    ):
        return [
            Intent(
                "clarify",
                value="Try one action at a time. I did not run any of that sequence.",
            )
        ]
    return result
