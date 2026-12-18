import re
from bs4 import BeautifulSoup

def parse_applicants(html: str) -> tuple[str | None, int | None]:
    soup = BeautifulSoup(html or "", "html.parser")
    caption = soup.select_one(".num-applicants__caption")
    if not caption:
        return None, None
    text = " ".join(caption.get_text(" ", strip=True).split())
    match = re.search(r"\d[\d,.]*", text)
    number = int(match.group().replace(",", "").replace(".", "")) if match else None
    return (text, number) if text else (None, None)
