"""Convert explicit English instructions into a bounded plan. No shell or code actions."""

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from .windows import KEYS, RISK, Halt


def norm(text):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", str(text)).casefold()))


def plain(text):
    return " ".join(text.replace("“", '"').replace("”", '"').split()).strip()


_LEAD_IN = re.compile(
    r"^(?:(?:hey |okay |ok |hi |hello )?(?:kite|kyte)|"
    r"c[’']?mon|come on|okay|ok|all right|alright|hey|well|um+|uh+|er+|so|please|"
    r"can you|could you|would you(?: mind)?|will you|kindly|go ahead and|"
    r"i (?:want|need) you to|i(?:'d| would) like you to|just|now|then|and)\b[\s,.:;!?–—-]+",
    re.I,
)


def strip_request(text):
    """Consume lead-ins at the beginning only. Never rewrite a dictated payload."""
    remaining = plain(text)
    for _ in range(10):
        match = _LEAD_IN.match(remaining)
        if not match:
            break
        remaining = remaining[match.end() :]
        if "would you mind" in match.group(0).casefold():
            verb, _, rest = remaining.partition(" ")
            base = {
                "launching": "launch",
                "starting": "start",
                "opening": "open",
                "clicking": "click",
                "typing": "type",
                "minimizing": "minimize",
                "switching": "switch",
                "exiting": "exit",
                "scrolling": "scroll",
                "closing": "close",
            }.get(verb.lower())
            if base:
                remaining = f"{base} {rest}".rstrip()
    return remaining.strip()


def sensitive(s):
    return bool(
        RISK.search(s)
        or re.search(
            r"\b(?:delete|send|submit|payment|checkout|transfer|erase|publish|subscribe|purchase|pay|buy|password|sign out|sign in|turn off protection|uninstall|install|restart|allow access|run as administrator|format disk|private key|accept all|remove account)\b",
            norm(s),
        )
    )


def continuation(text):
    return bool(
        re.search(
            r"\b(?:and|then|to|and then|followed by|in the|click on the|click on|click the|on the|into the|please click on|type in|can you|could you|please|i want you to|press the|write the|put the|scroll to|click|type|press|select the|open the)$",
            norm(text),
        )
    )


@dataclass(frozen=True)
class Node:
    label: str
    role: str
    box: tuple[int, int, int, int]
    uid: str = ""
    source: str = "ui"
    focused: bool = False

    @property
    def point(self):
        x0, t, r, b = self.box
        return (x0 + r) // 2, (t + b) // 2

    def contains(self, p):
        x0, t, r, b = self.box
        return x0 <= p[0] < r and t <= p[1] < b

    @property
    def area(self):
        x0, t, r, b = self.box
        return (r - x0) * (b - t)

    @property
    def readable(self):
        return (self.label or self.role)[:90]


@dataclass(frozen=True)
class Step:
    kind: str
    value: str = ""
    node: Node | None = None
    point: tuple[int, int] | None = None

    @property
    def pos(self):
        return self.node.point if self.node else self.point

    def describe(self):
        value = self.node.readable if self.node else self.value
        if self.kind == "type":
            return "Type “" + value + "”"
        if self.kind == "key":
            return "Press " + value
        if self.kind == "scroll":
            return "Scroll " + value
        verb = {"move": "Point to", "click": "Click"}.get(self.kind, "Select")
        if value:
            return verb + " " + value
        return f"{verb} the marked location"


@dataclass
class Plan:
    steps: list[Step] = field(default_factory=list)
    answer: str = ""
    review: bool = False
    source: str = "Direct"

    def check(self):
        if self.answer:
            return self
        if not self.steps or len(self.steps) > 12:
            raise Halt("Please give between one and twelve steps.")
        for s in self.steps:
            if s.kind not in ("type", "click", "move", "key", "scroll"):
                raise Halt("Unsupported command.")
            if s.kind == "type" and (not s.value or len(s.value) > 350 or not s.value.isprintable()):
                raise Halt("Use one line of text up to 350 characters.")
            if s.kind == "key" and s.value not in KEYS:
                raise Halt("That key is unavailable.")
            if s.kind == "scroll" and s.value not in ("up", "down"):
                raise Halt("Say scroll up or scroll down.")
            if s.kind in ("click", "move") and s.pos is None:
                raise Halt("Missing click location.")
            if s.kind == "click" and s.node and sensitive(s.node.readable):
                raise Halt("Please handle that sensitive action yourself.")
            if s.node and s.node.source == "ocr":
                self.review = True
            if s.point and s.kind == "click":
                self.review = True
        return self


NUMBERS = "zero one two three four five six seven eight nine ten eleven twelve".split()
SYN = {
    "add": "plus",
    "subtract": "minus",
    "times": "multiply by",
    "multiply": "multiply by",
    "multiplied by": "multiply by",
    "divide": "divide by",
    "equal": "equals",
    "clear all": "clear",
    "return": "enter",
    "centre": "center",
    "search box": "search",
}


def canonical(v):
    v = norm(v)
    v = re.sub(r"^(?:(?:the|a|an|on|at|to|that|this|button|label|option|called|named)\s+)+", "", v)
    v = re.sub(r"(?:\s+(?:button|field|input|box|option|tab|link|icon|please))+$", "", v)
    if v.isdigit() and len(v) <= 2 and int(v) < len(NUMBERS):
        return NUMBERS[int(v)]
    return SYN.get(v, v)


def match_node(label, nodes, *, allow_near=False):
    raw = norm(label)
    if not raw:
        return None
    if raw in (
        "text field",
        "text box",
        "input field",
        "first field",
        "search field",
        "editor",
        "document",
        "text area",
        "address bar",
    ):
        fields = [n for n in nodes if n.role in ("field", "document")]
        if len(fields) == 1:
            return fields[0]
    key = canonical(label)
    if not key:
        return None
    matches = []
    for node in nodes:
        name = norm(node.label)
        if not name:
            continue
        keyname = canonical(name)
        if raw == name:
            score = 108
        elif keyname == key:
            score = 103
        elif keyname and len(key) >= 3 and (keyname.startswith(key + " ") or keyname.endswith(" " + key)):
            score = 91
        elif allow_near and min(len(key), len(keyname)) >= 4:
            score = int(93 * SequenceMatcher(None, key, keyname).ratio())
            if score < 79:
                continue
        else:
            continue
        if node.role == "label":
            score -= 17
        if node.source == "ocr":
            score -= 7
        if node.role == "field" and re.search(r"\b(field|input|box|area)\b", raw):
            score += 20
        matches.append((score, node))
    if not matches:
        return None
    matches.sort(key=lambda pair: -pair[0])
    tied = [n for score, n in matches if score == matches[0][0]]
    if len(tied) > 1 and any(not tied[0].contains(n.point) for n in tied[1:]):
        if allow_near:
            return None
        raise Halt(
            "There is more than one match. Use the numbers on the preview or a more specific name."
        )
    return min(tied, key=lambda n: n.area)


def split(text):
    values = []

    def quoted(m):
        values.append(m.group(1))
        return f"@{len(values) - 1}@"

    masked = re.sub(r'"([^"]*)"', quoted, strip_request(text))
    pattern = (
        r"(?:[.,;!?]\s*|\s+(?:(?:and\s+)?then|and|after that|followed by)\s+|\s+)"
        r"(?=(?:(?:and|then|please)\s+)*(?:click|tap|type|enter text|write|press|choose|select|scroll|point to|move to|put|fill|set)\b)"
    )
    sections = re.split(pattern, masked, flags=re.I)
    pieces = []
    for s in sections:
        s = strip_request(s.strip(" \t,.!?;"))
        # Short spoken commands often acquire a comma after the verb. The
        # literal placeholders stay masked while we normalize that punctuation.
        s = re.sub(
            r"^(click|tap|type|press|choose|write|scroll|select|enter|move|point)[,.:!]\s+",
            r"\1 ",
            s,
            flags=re.I,
        )
        if not s or s.lower() in ("and", "then", "and then", "please"):
            continue
        s = re.sub(
            r"@(\d+)@", lambda m: '"' + values[int(m[1])] + '"' if int(m[1]) < len(values) else m[0], s
        )
        pieces.append(s)
    return pieces


def literal(value):
    v = value.strip()
    if v.startswith('"') and v.endswith('"'):
        return v[1:-1]
    return v


def parse(text, nodes, size, numbered=None):
    """None requests a visual interpretation. Never execute a matched prefix alone."""
    req = strip_request(text)
    steps = []
    if not req:
        return None
    if re.search(
        r"\b(?:do not|don t|not sure|never|stop|cancel|instead of)\b", norm(req)
    ) and not re.match(r"^(?:type|write) ", req, re.I):
        raise Halt("I left the window alone. Give a fresh, positive instruction.")
    if sensitive(re.sub(r'"[^"]*"', "", req)) and not re.match(
        r"^(?:what|how|where|why|when|which|tell|describe|summarize|read|explain)\b", req, re.I
    ):
        raise Halt("Please handle that sensitive action yourself.")

    def locate(s):
        m = re.fullmatch(r"(?:number|label|mark|target|#)\s*(\d+|[a-z]+)", norm(s), re.I)
        if m and numbered:
            key = m[1].lower()
            i = NUMBERS.index(key) if key in NUMBERS else int(key) if key.isdigit() else 0
            if 0 < i <= len(numbered):
                return numbered[i - 1]
            raise Halt("That number is not on the preview.")
        return match_node(s, nodes)

    for phrase in split(req):
        low = norm(phrase)
        if low in ("scroll up", "scroll down", "scroll up a bit", "scroll down a bit"):
            steps.append(Step("scroll", low.split()[1]))
            continue
        if low.removeprefix("press ").removesuffix(" key") in KEYS:
            steps.append(Step("key", low.removeprefix("press ").removesuffix(" key")))
            continue
        m = re.fullmatch(r"(?:fill|set|change)\s+(?:the )?(.+?)\s+(?:with|to|as)\s+(.+)", phrase, re.I)
        rev = re.fullmatch(
            r"(?:type|put|write|enter)\s+(.+?)\s+(?:in|into|on)\s+(?:the\s+)?(.+)", phrase, re.I
        )
        if m or rev:
            node = locate(m[1] if m else rev[2])
            if node and node.role in ("field", "document"):
                steps.extend([Step("click", node=node), Step("type", literal(m[2] if m else rev[1]))])
                continue
            if m or low.startswith("put "):
                return None
        m = re.fullmatch(
            r"(?:type(?: in| out)?|enter text|write(?: literally)?|input|enter)\s+(.+)", phrase, re.I
        )
        if m:
            steps.append(Step("type", literal(m[1])))
            continue
        m = re.fullmatch(
            r"(click(?: on)?|tap(?: on)?|choose|select|press|point(?: at| to)?|move(?: the (?:mouse|cursor|pointer))?(?: to)?|hover(?: over)?)\s+(.+)",
            phrase,
            re.I,
        )
        if m:
            kind = "move" if m[1].lower().startswith(("point", "move", "hover")) else "click"
            label = m[2].strip(' "')
            if re.fullmatch(
                r"(?:the )?(?:cent(?:er|re)|middle)(?: of (?:the )?(?:window|screen))?", label, re.I
            ):
                steps.append(Step(kind, point=(size[0] // 2, size[1] // 2)))
                continue
            node = locate(label)
            if not node:
                return None
            steps.append(Step(kind, node=node))
            continue
        return None
    return Plan(steps).check() if steps else None


def is_question(q):
    return bool(
        re.match(
            r"^(what|when|how|which|where|who|why|summari[sz]e|read|tell|explain|describe|do you|can you see|is this|are there|does|show me how)\b",
            strip_request(q),
            re.I,
        )
    )


def calculator_sequence(query, nodes):
    """Map spoken arithmetic onto the actual calculator keys. Never evaluate user text."""
    if not any(n.uid == "num7Button" for n in nodes) or not any(n.uid == "equalButton" for n in nodes):
        return None
    expr = strip_request(query).lower().rstrip(".?!")
    math_mode = bool(re.match(r"^(?:what is|what\'s|calculate|compute|add|work out)\s+", expr))
    expr = re.sub(r"^(?:what is|what\'s|calculate|compute|work out)\s+", "", expr)
    expr = re.sub(r"(\d)\s*[x×]\s*(\d)", r"\1 times \2", expr)
    expr = (
        expr.replace("÷", " divide ")
        .replace("=", " equals ")
        .replace("+", " plus ")
        .replace("-", " minus ")
        .replace("*", " times ")
        .replace("/", " divide ")
    )
    expr = re.sub(
        r"\b(?:and then|and|then|tap|press|click|on|the|hit|key|button|please)\b|[,\s]+", " ", expr
    )
    expr = (
        " ".join(expr.split())
        .replace("multiplied by", "times")
        .replace("divided by", "divide")
        .replace("multiply by", "times")
    )
    if not expr:
        return None
    keys = []
    ops = {
        "plus": "plusButton",
        "minus": "minusButton",
        "times": "multiplyButton",
        "divide": "divideButton",
        "equals": "equalButton",
        "equal": "equalButton",
        "clear": "clearButton",
        "point": "decimalSeparatorButton",
    }

    def digit(n):
        return f"num{n}Button"

    for word in expr.split():
        if word in NUMBERS:
            word = str(NUMBERS.index(word))
        if word in ops:
            keys.append(ops[word])
        elif re.fullmatch(r"\d+(?:\.\d+)?", word):
            keys.extend(digit(char) if char != "." else "decimalSeparatorButton" for char in word)
        else:
            return None
    if not keys:
        return None
    if math_mode:
        if not any(i in keys for i in ["plusButton", "minusButton", "multiplyButton", "divideButton"]):
            return None
        if keys[-1] != "equalButton":
            keys.append("equalButton")
        if keys[0] != "clearButton":
            keys.insert(0, "clearButton")
    elif not re.match(r"^(?:click|press|tap|hit|clear)\b", norm(query)) and "equalButton" not in keys:
        return None
    mapping = {n.uid: n for n in nodes if n.role == "button"}
    if not all(k in mapping for k in keys):
        return None
    return Plan([Step("click", node=mapping[k]) for k in keys], source="Calculator").check()


def open_request(raw):
    """Map spoken app aliases to a closed list before requiring a window."""
    text = strip_request(raw)
    text = re.sub(r"^(?:hey[, ]+|ok[, ]+|hello[, ]+)?(?:kite|kai|kyle|kites)[, .]+", "", text, flags=re.I)
    text = strip_request(text)
    text = re.sub(r"^(?:(?:no|sorry)[ ,]+)?i (?:said|meant|asked you to)\b[,\s.:]+", "", text, flags=re.I)
    text = strip_request(text)
    if re.search(r"\b(?:never|don t|do not|cancel|stop|instead of|donot|not|except)\b", norm(text)):
        return None
    m = re.fullmatch(
        r"(?:(?:open(?:\s+up)?|start(?:\s+up)?|launch|bring up|pull up|switch (?:to|over to)|use|show(?: me)?|go to|run|pop open|bring back|take me to|fire up)[\s,.:;-]*)?"
        r"(?:(?:my|a|the|windows|microsoft|default|an)[\s-]+)*"
        r"(calculator(?:s)?|calc(?:\s*ulator)?|calculate(?:r|or)|calcu\s*lator|cal[kc]ulator|note[\s-]?pad|paint|(?:google[ ,.-]*)?chrome|(?:microsoft )?edge|(?:mozilla )?firefox|file explorer|windows explorer)"
        r"(?:[ ,]+(?:app|application|browser|window|now|for me|please|on (?:my|the) (?:pc|computer|laptop|desktop|screen)|right now|again|thanks|thank you))*"
        r"(?:[.!,;:\s]+(?:(?:and|then|please|also)\s+)*(.*?))?[.?!]*",
        text,
        re.I,
    )
    if not m:
        return None
    name = norm(m[1]).replace(" ", "")
    key = {
        "notepad": "notepad",
        "paint": "paint",
        "googlechrome": "chrome",
        "chrome": "chrome",
        "microsoftedge": "edge",
        "edge": "edge",
        "firefox": "firefox",
        "mozillafirefox": "firefox",
        "fileexplorer": "explorer",
        "windowsexplorer": "explorer",
    }.get(name, "calculator")
    rest = (m[2] or "").strip(" \t.,!?;")
    if norm(rest) in {"please", "for me", "right now", "now", "please for me"}:
        rest = ""
    if rest and not re.match(
        r"^(?:click|tap|type|enter|press|write|scroll|compute|calculate|point|move|what|read|show)\b",
        rest,
        re.I,
    ):
        return None
    return key, rest
