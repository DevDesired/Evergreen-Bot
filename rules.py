"""The bylaws, as far as a bot can check them. Article and section numbers match the Evergreen Mesh Discord By-Laws.

These only look for words and patterns. They cannot tell a joke from an insult, so a match here is never punished by the bot:
it only asks a mod to take a look. The few things the bot acts on by itself are in cogs/automod.py.
"""
import re
import unicodedata
from typing import NamedTuple


class Rule(NamedTuple):
    key: str
    name: str
    section: str
    urgent: bool
    words: re.Pattern
    unless: re.Pattern | None = None    # skip it if this is in the message too


def _any(*parts, case=False):
    return re.compile(r"(?<!\w)(?:" + "|".join(parts) + r")(?!\w)", 0 if case else re.I)


YOU_ARE = r"(?:you(?:'?re| are)|u r|ur) (?:such )?(?:an? )?(?:(?:fucking|total|complete|absolute|literal) )*"
RADIO = _any(r"mesh\w*", r"radios?", r"hams?", r"fcc", r"lora\w*", r"repeaters?", r"spectrum", r"part 97", r"part 15", r"amateur",
             r"antennas?", r"tariffs?", r"arrl", r"ised", r"900 ?mhz", r"frequenc\w+")

RULES = (
    Rule("threat", "Possible threat", "Article IV, Section 4 (Immediate Enforcement)", True, _any(
        r"kys", r"kill (?:yo)?ur ?self", r"(?:i'?ll|i will|i'?m going to|i'?m gonna|imma) (?:kill|murder|shoot|stab|hurt|beat|find) (?:you|u|him|her|them)",
        r"i know where (?:you|u) live", r"(?:you|u) should die", r"hope (?:you|u) die")),
    Rule("privacy", "Possible private information", "Article III, Section 3 (Privacy)", True, _any(
        r"dox+(?:ed|ing|x?es)?", r"(?:his|her|their|your|ur) (?:home|street) address", r"(?:his|her|their|your|ur) address is",
        r"(?:\(\d{3}\) ?|\d{3}[-.])\d{3}[-. ]\d{4}", r"\d{3}-\d{2}-\d{4}",
        # Street addresses need their capital letters, so "20 miles down the road" does not count
        r"\d{2,5} (?-i:(?:[NSEW]{1,2}\.? )?(?:(?:[A-Z][a-z]+|\d+(?:st|nd|rd|th)) ){1,3}(?:Street|St|Avenue|Ave|Road|Rd|Lane|Ln|Boulevard|Blvd|Court|Ct|Drive|Dr))")),
    Rule("respect", "Possible harassment", "Article III, Section 1 (Respect)", False, _any(
        YOU_ARE + r"(?:idiot|moron|stupid|dumb\w*|loser|pathetic|worthless|imbecile|clown|piece of shit|asshole|bitch|useless|trash|garbage)",
        r"(?:fuck|screw) (?:you|u)", r"fuck off", r"stfu", r"shut (?:the (?:fuck|hell) )?up", r"go to hell",
        r"(?:nobody|no one) (?:likes|wants|cares about) (?:you|u)")),
    Rule("content", "Possible adult or disturbing content", "Article III, Section 2 (Content)", False, _any(
        r"porn\w*", r"pornhub", r"onlyfans", r"xvideos", r"xxx", r"nudes", r"hentai", r"nsfw")),
    Rule("politics", "Possible politics", "Article III, Section 6 (Politics)", False, _any(
        r"trump(?:'s|ism|ers?)?", r"biden", r"kamala", r"obama", r"maga", r"republicans?", r"democrats?", r"gop", r"left[- ]wing(?:er)?s?",
        r"right[- ]wing(?:er)?s?", r"leftists?", r"libtards?", r"antifa", r"fascis\w+", r"abortions?", r"gun control",
        r"presidential election", r"zionis\w+", r"gaza", r"white supremac\w+"), RADIO),
    Rule("ads", "Possible advertising", "Article III, Section 5 (Self-Promotion)", False, _any(
        r"(?:check out|visit|follow|subscribe to|support) my (?:\w+ ){0,2}(?:channel|store|shop|etsy|ebay|patreon|stream|twitch|youtube|website|page|business)",
        r"(?:i'?m|i am) selling", r"selling my", r"for sale", r"wts", r"wtb", r"dm me (?:to buy|for price\w*|if interested)",
        r"(?:promo|discount|coupon|referral) (?:code|link)", r"use (?:my )?code \w+", r"gofundme")),
)
BY_KEY = {r.key: r for r in RULES}


def plain(text):
    """Undo the easy ways of hiding a word: odd letters, invisible characters and extra spaces."""
    text = unicodedata.normalize("NFKC", text).replace("’", "'")
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    return re.sub(r"\s+", " ", text)


def look(text):
    """Returns (rule, the words that matched) for the most serious match, or None."""
    text = re.sub(r"<[@#:][^>]*>", " ", plain(text))
    for rule in RULES:
        found = rule.words.search(re.sub(r"https?://\S+", " ", text) if rule.key == "privacy" else text)
        if found and not (rule.unless and rule.unless.search(text)):
            return rule, found.group(0)
    return None


INVITE = re.compile(r"discord(?:\.gg|(?:app)?\.com/invite)/([\w-]+)", re.I)
HOST = re.compile(r"(?:https?://|(?<![\w@.-]))((?:[a-z0-9-]+\.)+[a-z]{2,24})(?![\w-])", re.I)
# Look-alikes of the sites scammers copy the most
FAKE = re.compile(r"(?:d[il1]s[ck]+[o0]r[dcl]*\w*-?(?:gift|nitro)s?|(?:free|get)-?(?:discord-?)?nitro|stea[mn]+c[o0]m+[a-z]*n[il]*[t1]*y\w*)\.", re.I)
REAL = ("discord.com", "discord.gg", "discordapp.com", "discord.gift", "discordapp.net", "steamcommunity.com", "steampowered.com")


def scam_link(text, known):
    """The first known or look-alike scam site in a message, or None."""
    for host in HOST.findall(plain(text).lower()):
        host = host.removeprefix("www.")
        if any(host == r or host.endswith("." + r) for r in REAL):
            continue
        parts = host.split(".")
        if any(".".join(parts[n:]) in known for n in range(len(parts) - 1)) or FAKE.search(host + "."):
            return host
    return None


# ---- arguments

STRONG = BY_KEY["respect"].words
HEATED = _any(r"you'?re (?:wrong|lying|full of it|being \w+|the problem)", r"(?:that'?s|what) (?:a lie|bs|bullshit|nonsense|ridiculous)", r"bullshit", r"liar",
              r"wtf", r"what(?:'s| is) your problem", r"your problem", r"get over (?:it|yourself)", r"grow up", r"stop (?:lying|acting|being|talking)",
              r"no(?:body| one) asked", r"who asked", r"(?:you|u) (?:clearly|obviously|literally)", r"(?:you|u) (?:don'?t|dont) (?:even )?know",
              r"(?:you|u) have no (?:idea|clue)", r"don'?t (?:talk|speak) to me", r"leave me alone", r"back off", r"seriously\?+", r"are you (?:kidding|serious|stupid|dumb)",
              r"ridiculous", r"pathetic", r"ignorant", r"arrogant", r"toxic", r"childish", r"drama", r"whatever,? (?:man|dude|bro)", r"get lost", r"i never said",
              r"stupid", r"idiots?", r"moron", r"asshole", r"piss(?:ed)? off", r"sick of (?:you|this|your)")


def heat(text, at_someone):
    """How angry one message looks, from 0 to about 6. at_someone means it replies to or mentions a person."""
    text = plain(text)
    points = 3 if STRONG.search(text) else 2 if HEATED.search(text) else 0
    letters = [ch for ch in text if ch.isalpha()]
    words = [w for w in text.split() if len(w) > 2 and w.isalpha()]
    if len(words) >= 3 and sum(ch.isupper() for ch in letters) >= 0.8 * len(letters):
        points += 2
    if re.search(r"[!?]{3,}", text):
        points += 1
    return points + 1 if points and at_someone else points
