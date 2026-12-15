"""Owner-taught preferences and private notes for a single Daybook conversation."""
import re

KEY = r"[\w][\w '\-]{0,47}"
SAVE = re.compile(r"(?:please )?remember (?:that )?my (" + KEY + r") (?:is|are) (.+)", re.I)
FORGET = re.compile(r"forget my (" + KEY + r")[.!]?", re.I)
GET = re.compile(r"what (?:is|are) my (" + KEY + r")[?!.]?", re.I)
MUSIC = re.compile(r"(?:please )?(?:play|put on|find)(?: me)? (.+?)(?: on spotify)?[.!]?", re.I)
NOTE = re.compile(r"(?:save|capture) (?:a )?(meeting note|social draft) (?:for |called |titled )?([^:\n]{1,80}):\s*([\s\S]+)", re.I)
LIST = {"show my meeting notes":"meeting note","show my social drafts":"social draft"}
READ = re.compile(r"(?:read|show) (?:my |the )?(meeting note|social draft) (?:for |called |titled )?(.+)", re.I)
STOP = {"a","an","my","the","this","that","can","you","please","for","some","play","with","and","what","about","from","make","plan"}


def words(text):
    return {w for w in re.findall(r"[\w]+",text.casefold()) if w not in STOP}


def relevant(state, text):
    matches = []
    terms = words(text)
    for key, value in state.get("preferences",{}).items():
        overlap = len(terms & words(key))
        if overlap:
            matches.append((overlap,key,value))
    matches.sort(key=lambda item:(-item[0],item[1]))
    return {key:value for _,key,value in matches[:3]}


def music(state, text):
    match = MUSIC.fullmatch(text.strip())
    if not match or len(text)>200 or re.search(r"[\n;]|\b(?:and then|also|then|send|email|schedule|reserve|book|calendar)\b",text,re.I):
        return None
    if not re.search(r"\b(?:music|playlist|spotify|jazz|lo-fi|lofi|hip hop|rock|pop|classical|instrumental|songs|beats)\b",text,re.I):
        return None
    phrase = match[1].strip()
    if re.search(r"\b(?:my|vibe|mood)\b",phrase,re.I):
        choices = relevant(state,phrase)
        if choices:
            # Match a music preference only. Ordinary private notes never enter a Siri phrase.
            for key, value in choices.items():
                if words(key) & {"music","playlist"} and (words(key)-{"music","playlist","favorite"}) <= words(phrase):
                    phrase = value
                    break
    return "Say to Siri: “Hey Siri, play " + phrase + " on Spotify.”"


def command(state, text):
    clean = text.strip()
    short = clean.casefold().rstrip(".!?")
    prefs = state.get("preferences",{})
    if short in {"what do you remember about me","show my preferences","show my saved preferences"}:
        return ("Saved preferences:\n"+"\n".join(f"{k}: {v}" for k,v in sorted(prefs.items()))
                if prefs else "You have no saved preferences. Try “Remember my focus music is instrumental jazz.”")
    if match := SAVE.fullmatch(clean):
        key, value = match[1].strip().casefold(), match[2].strip().removesuffix(".")
        if not value or not value.isprintable() or len(value)>200:
            return "Use a single preference of 1 to 200 characters."
        if key not in prefs and len(prefs)>=60:
            return "Your 60 preference slots are full. Forget an old preference to add another."
        state.setdefault("preferences",{})[key] = value
        return "I’ll remember your " + key + "."
    if match := FORGET.fullmatch(clean):
        key = match[1].strip().casefold()
        if key in prefs:
            del prefs[key]
            return "Removed your saved " + key + " preference."
        return "There is no saved preference named " + key + "."
    if (match := GET.fullmatch(clean)) and match[1].strip().casefold() in prefs:
        return prefs[match[1].strip().casefold()]
    if phrase := music(state,clean):
        return phrase
    entries = state.get("personal_entries",[])
    if match := NOTE.fullmatch(clean):
        kind,title,body = match[1].casefold(),match[2].strip(),match[3].strip()
        if not title or not body or len(body)>5000:
            return "Give the note a title and up to 5,000 characters of text."
        if any(e["kind"]==kind and e["title"].casefold()==title.casefold() for e in entries):
            return "That title is already saved. Choose a different title to keep both versions."
        state.setdefault("personal_entries",[]).append({"kind":kind,"title":title,"text":body})
        return "Saved your " + kind + " “" + title + "” on your Mac."
    if short in LIST:
        titles = [e["title"] for e in entries if e["kind"]==LIST[short]]
        return "\n".join(titles) if titles else "No saved "+LIST[short]+"s."
    if match := READ.fullmatch(clean):
        kind,title = match[1].casefold(),match[2].strip().rstrip(".!?").casefold()
        found = next((e for e in entries if e["kind"]==kind and e["title"].casefold()==title),None)
        if found:
            return found["text"]
        if re.search(r"\b(?:and|then|summarize|extract)\b",title,re.I):
            return None
        return "I couldn’t find that "+kind+"."
    return None



def context(state, text):
    data = {}
    prefs = relevant(state,text)
    if prefs:
        data["saved_preferences"] = prefs
    for entry in state.get("personal_entries",[]):
        if entry["kind"] in text.casefold() and entry["title"].casefold() in text.casefold():
            data["selected_notebook_entry"] = {**entry,"text":entry["text"][:3000]}
            break
    return data
