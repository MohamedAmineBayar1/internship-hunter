"""Location and posting language normalization helpers."""
import re

COUNTRIES = ["France", "Germany", "UK", "Switzerland", "Spain", "Netherlands", "Italy", "Ireland",
             "Belgium", "Austria", "Denmark", "Sweden", "Norway", "Finland", "Poland", "Portugal",
             "Luxembourg", "Romania", "Latvia", "Lithuania", "Estonia", "Czech Republic", "Greece",
             "Hungary", "Croatia", "Slovenia", "Slovakia", "Bulgaria", "Iceland", "Malta", "Cyprus"]


def country_of(location: str) -> str:
    text = (location or "").strip()
    tail = text.rsplit(",", 1)[-1].strip()
    aliases = {name.casefold(): name for name in COUNTRIES}
    aliases.update({"united kingdom": "UK", "england": "UK", "scotland": "UK", "czechia": "Czech Republic",
                    "deutschland": "Germany", "schweiz": "Switzerland", "suisse": "Switzerland",
                    "nederland": "Netherlands", "españa": "Spain", "italia": "Italy", "belgique": "Belgium"})
    if tail.casefold() in aliases:
        return aliases[tail.casefold()]
    maps = {"France": ("paris", "rennes", "lyon", "toulouse", "bordeaux", "nice", "lille", "nantes", "grenoble", "strasbourg"), "Switzerland": ("zürich", "zurich", "geneva", "basel", "lausanne"), "UK": ("london", "manchester", "cambridge", "oxford"), "Germany": ("berlin", "munich", "hamburg"), "Netherlands": ("amsterdam",), "Spain": ("madrid", "barcelona"), "Italy": ("milan", "rome"), "Ireland": ("dublin",)}
    low = text.casefold()
    return next((country for country, cities in maps.items() if any(city in low for city in cities)), "Other")

WORDS = {"English": "the and of to in for with is you we our this that from", "French": "le la les des et en un une pour avec dans votre vous du", "German": "der die das und in für mit von zu ein eine ist", "Spanish": "el la los las de y en para con una un que", "Italian": "il lo la gli le di e in per con una un", "Dutch": "de het een en van voor met in op zijn"}
def detect_language(text: str) -> str:
    tokens = re.findall(r"[\w']+", (text or "").casefold())
    scores = {lang: sum(tokens.count(word) for word in words.split()) for lang, words in WORDS.items()}
    winner = max(scores, key=scores.get)
    return winner if scores[winner] >= 2 else ""

def normalize_language(value: str) -> str:
    value = (value or "").split("/")[0].strip().casefold()
    return next((lang for lang in WORDS if lang.casefold() == value), "")
