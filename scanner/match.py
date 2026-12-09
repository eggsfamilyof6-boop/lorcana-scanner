"""Match eBay listing titles to watchlist cards and read what kind of listing it is."""
import re
import unicodedata

FAKE_WORDS = [
    "proxy", "orica", "custom", "replica", "fan art", "fanart", "metal card", "gold card",
    "case", "sleeve", "display", "magnetic", "playmat", "digital", "not real", "reprint",
    "unofficial", "art card", "sticker", "poster", "deck box", "binder only", "empty",
    "code card", "acrylic", "frame", "stand", "inspired", "handmade", "3d print",
]
FOREIGN_WORDS = ["japanese", "japan", " jp ", "jpn", "german", "deutsch", "french", "francais",
                 "chinese", "italian", "italiano", "spanish", "espanol", "korean"]
CONDITION_WORDS = ["damaged", "damage", "crease", "creased", "bent", "curl", "curled", "curling",
                   "warp", "warped", "played", " lp", " mp", " hp", "heavily", "moderately",
                   "lightly played", "as is", "as-is", "scratch", "scratched", "dent", "ding",
                   "whitening", "wear", "worn", "flaw", "miscut", "off center", "off-center"]
LOT_WORDS = ["lot", "binder", "collection", "bundle", "bulk", "x2", "x3", "x4", "playset"]
OTHER_GRADERS = ["cgc", "bgs", "beckett", "tag ", "tag grading", "sgc", "ace grading", "ags", "hga", "ccc", "pcg ", "pcg9", "pcg 9", "pcg 10", "mnt grading", "gma"]

SET_WORDS = {
    1: ["first chapter", "chapter 1", "set 1"], 2: ["floodborn"], 3: ["inklands"],
    4: ["ursula's return", "ursulas return"], 5: ["shimmering skies"], 6: ["azurite sea"],
    7: ["archazia"], 8: ["reign of jafar", "jafar"], 9: ["fabled"], 10: ["whispers"],
    11: ["winterspell"], 12: ["wilds unknown"], 13: ["attack of the vine"], 14: ["hyperia"],
    15: ["inkdark"],
}


def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = s.replace("’", "'")
    return " " + re.sub(r"[^a-z0-9/#'&]+", " ", s) + " "


def words(s):
    return [w for w in re.findall(r"[a-z0-9']+", norm(s)) if len(w) > 2 and w not in ("the", "and")]


class Matcher:
    def __init__(self, watchlist):
        self.cards = []
        for c in watchlist:
            name, _, version = c["card"].partition(" - ")
            set_no = int(c["set"].split(" - ")[0]) if c["set"].split(" - ")[0].isdigit() else None
            self.cards.append(dict(c, _name=words(name), _version=words(version), _set_no=set_no))

    def match(self, title):
        """Return (card, score) for the best watchlist match in a title, or (None, 0)."""
        t = norm(title)
        best, best_score = None, 0
        for c in self.cards:
            if not c["_name"] or f" {c['_name'][0]} " not in t:
                continue
            full_name = all(f" {w} " in t for w in c["_name"])
            vhit = sum(1 for w in c["_version"] if f" {w} " in t) if c["_version"] else 0
            # sellers often drop part of a name ("Mickey Trumpeter"): then the whole subtitle must be there
            if not full_name and not (c["_version"] and vhit == len(c["_version"])):
                continue
            score = 3
            num = c["number"]
            num_hit = bool(num and (re.search(rf"[ #]0*{num}\s*/\s*2\d\d", t) or re.search(rf" #0*{num} ", t)))
            shown = re.findall(r"[ #]0*(\d{1,3})\s*/\s*2\d\d", t)
            if num and shown and not num_hit:
                continue  # title shows a different card number: another version of this character
            rar = c["rarity"].lower()
            special = next((w for w in ("enchanted", "iconic", "illustrious", "epic") if w in rar), None)
            if special and not num_hit:
                alt = {"illustrious": ("illustrious", "serialized", "serial"), "epic": ("epic",)}.get(special, (special,))
                if not any(a in t for a in alt):
                    continue  # no number and no rarity word: almost always the common version
            if special and special not in t and re.search(r" non ?foil | super rare | legendary | uncommon | common | regular | reg ", t):
                continue  # seller says it's a lower rarity
            if num_hit:
                score += 3
            if c["_version"]:
                score += 2 * vhit / len(c["_version"])
            if c["_set_no"]:
                if any(sw in t for sw in SET_WORDS.get(c["_set_no"], [])):
                    score += 1
                elif any(sw in t for n, ws in SET_WORDS.items() if n != c["_set_no"] for sw in ws):
                    score -= 2  # title names a different set
            rarity = c["rarity"].lower()
            if "enchanted" in rarity and "enchanted" in t:
                score += 1
            if rarity == "iconic" and "iconic" in t:
                score += 1
            if rarity.startswith("promo"):
                if any(k in t for k in ("promo", "challenge", "d23", "cruise", "top 8", "top 32", "prize")):
                    score += 1
                else:
                    score -= 2
            if score > best_score:
                best, best_score = c, score
        # need the name plus a number match or most of the subtitle
        if best_score >= 5:
            return best, best_score
        return None, 0

    def match_all(self, title):
        """For lots: every watchlist card named in the title (one per card)."""
        t = norm(title)
        found = []
        for c in self.cards:
            if c["_name"] and all(f" {w} " in t for w in c["_name"]) and c["_version"] and \
                    sum(1 for w in c["_version"] if f" {w} " in t) >= max(1, len(c["_version"]) - 1):
                found.append(c)
        return found


def listing_kind(title):
    t = norm(title)
    if any(w in t for w in FAKE_WORDS):
        return "skip-fake-or-accessory"
    if any(w in t for w in FOREIGN_WORDS):
        return "skip-foreign"
    m = re.search(r"psa\s*(\d{1,2})", t)
    if m:
        g = int(m.group(1))
        return f"psa{g}" if g in (9, 10) else "psa-other"
    if any(w in t for w in OTHER_GRADERS):
        return "other-grader"
    if any(f" {w} " in t for w in LOT_WORDS) or len(re.findall(r"\b\d{1,3}\s*/\s*2\d\d\b", t)) >= 2 \
            or re.search(r"\(\s*\d+\s*cards?", t) or re.search(r" \d+ cards? ", t):
        return "lot"
    return "raw"


def condition_flags(title, condition_text=""):
    t = norm(title + " " + (condition_text or ""))
    return [w.strip() for w in CONDITION_WORDS if w in t]
