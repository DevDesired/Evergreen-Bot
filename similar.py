"""Works out whether two suggestions ask for the same thing by comparing their important words."""
import difflib
import re

# Words that say nothing about what the suggestion is
IGNORE = set("""a an the and or but if so to of in on at by for from with as is are was be been being it its this that these those there here
i im id ive me my we us our you your they them their he she people everyone someone user users can could would should will might may must do does
did dont doesnt have has had get got make making made add added adding put give let lets want wants need needs like love see seeing show shows
showing please pls plz thanks maybe perhaps just really very also too more some any all when where what which who how why because cause since while
about into onto up out over than then not no yes ok hey hi hello good great nice cool awesome better idea ideas suggestion suggestions suggest
think thought feel feature features option options ability able way thing things stuff something implement create include using use used web website
websites site sites page pages evergreen mesh one new would be instead able""".split())
REMOVE = {"remove", "delete", "disable", "hide", "stop", "without", "rid", "drop"}
SAME = {}
for group in ("dark night", "mode theme", "color colour", "phone mobile cellphone cell android iphone smartphone", "picture photo image pic screenshot",
              "guide tutorial howto instruction doc documentation walkthrough", "search find lookup", "event calendar meetup",
              "login signin signup account", "big large huge", "small tiny little", "fast quick speed", "repeater router",
              "message chat", "alert notification notify", "link url", "faq question"):
    first, *rest = group.split()
    SAME.update(dict.fromkeys(rest, first))


def stem(word):
    for end, new in (("ies", "y"), ("sses", "ss"), ("ing", ""), ("ed", ""), ("s", "")):
        if word.endswith(end) and len(word) - len(end) >= 3 and not word.endswith("ss"):
            return word[:-len(end)] + new
    return word


def words(text):
    """Returns the important words, and whether it asks to take something away."""
    text = re.sub(r"https?://\S+|<[^>]+>", " ", text.lower().replace("'", "").replace("’", ""))[:1500]
    raw = re.findall(r"\w+", re.sub(r"\bset(ting)?[ -]up\b", "setup", text))
    found = {stem(w) for w in raw if w not in IGNORE and w not in REMOVE}
    return {SAME.get(w, w) for w in found}, bool(REMOVE & set(raw))


def same_word(a, b):
    """Allows small typos in longer words."""
    if min(len(a), len(b)) >= 4 and a[0] == b[0] and sorted(a) == sorted(b):
        return True
    return a == b or (min(len(a), len(b)) >= 5 and a[0] == b[0] and difflib.SequenceMatcher(None, a, b).ratio() >= 0.83)


def score(one, two):
    """0 means nothing in common, 1 means the same thing."""
    (a, a_removes), (b, b_removes) = words(one), words(two)
    if not a or not b or a_removes != b_removes:
        return 0
    shared = sum(1 for w in a if any(same_word(w, x) for x in b))
    shared = min(shared, len(b))
    if shared < 2 and not (shared == len(a) == len(b)):
        return 0
    return (shared / min(len(a), len(b)) + shared / (len(a) + len(b) - shared)) / 2


def closest(text, others, limit=0.6):
    """The saved suggestions that look like the same idea, best match first."""
    scored = [(score(text, row["text"]), row) for row in others]
    return [row for points, row in sorted(scored, key=lambda x: -x[0]) if points >= limit]
