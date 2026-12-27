"""Languages Whisper accepts, as the ISO codes and the names providers reply with."""

from __future__ import annotations

from .ffmpeg import normalize_language_code

# openai/whisper tokenizer.LANGUAGES. Any other code is refused with a 400.
_NAMES = dict(pair.split(":") for pair in """
en:english zh:chinese de:german es:spanish ru:russian ko:korean fr:french ja:japanese
pt:portuguese tr:turkish pl:polish ca:catalan nl:dutch ar:arabic sv:swedish it:italian
id:indonesian hi:hindi fi:finnish vi:vietnamese he:hebrew uk:ukrainian el:greek ms:malay
cs:czech ro:romanian da:danish hu:hungarian ta:tamil no:norwegian th:thai ur:urdu
hr:croatian bg:bulgarian lt:lithuanian la:latin mi:maori ml:malayalam cy:welsh sk:slovak
te:telugu fa:persian lv:latvian bn:bengali sr:serbian az:azerbaijani sl:slovenian
kn:kannada et:estonian mk:macedonian br:breton eu:basque is:icelandic hy:armenian
ne:nepali mn:mongolian bs:bosnian kk:kazakh sq:albanian sw:swahili gl:galician mr:marathi
pa:punjabi si:sinhala km:khmer sn:shona yo:yoruba so:somali af:afrikaans oc:occitan
ka:georgian be:belarusian tg:tajik sd:sindhi gu:gujarati am:amharic yi:yiddish lo:lao
uz:uzbek fo:faroese ht:haitian_creole ps:pashto tk:turkmen nn:nynorsk mt:maltese
sa:sanskrit lb:luxembourgish my:myanmar bo:tibetan tl:tagalog mg:malagasy as:assamese
tt:tatar haw:hawaiian ln:lingala ha:hausa ba:bashkir jw:javanese su:sundanese
yue:cantonese
""".split())
_CODES = {name.replace("_", " "): code for code, name in _NAMES.items()}
# Codes YouTube declares for a language Whisper knows under another one.
_ALIASES = {"iw": "he", "fil": "tl", "nb": "no", "jv": "jw", "in": "id", "ji": "yi"}


def whisper_language(value: object) -> str | None:
    """"fr", "fr-FR" or "French" -> "fr"; None when Whisper does not know it."""
    name = str(value or "").strip().lower()
    if name in _CODES:
        return _CODES[name]
    code = normalize_language_code(name)
    code = _ALIASES.get(code, code)
    return code if code in _NAMES else None
