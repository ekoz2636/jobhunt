import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class ProfileError(Exception):
    pass


def _paragraphs(root: ET.Element) -> list[str]:
    result = []
    for p in root.iter(W + "p"):
        parts = []
        for el in p.iter():
            if el.tag == W + "t":
                parts.append(el.text or "")
            elif el.tag in (W + "tab", W + "br"):
                parts.append(" ")
        text = "".join(parts).strip()
        if text:
            result.append(text)
    return result


def load_profile(cv_path: Path) -> str:
    """CV text without the candidate's name (first paragraph) and contact lines."""
    cv_path = Path(cv_path)
    try:
        with zipfile.ZipFile(cv_path) as z:
            data = z.read("word/document.xml")
        paragraphs = _paragraphs(ET.fromstring(data))
    except FileNotFoundError:
        raise ProfileError(f"Файл резюме не найден: {cv_path}") from None
    except KeyError:
        raise ProfileError(f"В файле резюме нет word/document.xml: {cv_path}") from None
    except (zipfile.BadZipFile, ET.ParseError, OSError) as e:
        raise ProfileError(f"Не удалось прочитать резюме (.docx): {cv_path}: {e}") from None
    if not paragraphs:
        raise ProfileError(f"В файле резюме нет текста: {cv_path}")
    kept = [p for p in paragraphs[1:] if "@" not in p and "linkedin.com" not in p.lower()]
    return "\n".join(kept)
