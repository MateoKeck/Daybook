"""Owner-taught preferences and private notes for a single Daybook conversation."""
import re
from time import time

KEY = r"[\w][\w '\-]{0,47}"
SAVE = re.compile(r"(?:please )?remember (?:that )?my (" + KEY + r"?) (?:is|are) (.+)", re.I)
FORGET = re.compile(r"forget my (" + KEY + r")[.!]?", re.I)
QUOTED_TEXT = re.compile(
    r'''(?<!\S)"[^"]*"|“[^”]*”|(?<!\S)['‘](?!\d)'''
    r"(?:[^'‘’\n]|(?<=\w)['’](?=\w)|(?<=s)['’](?=\s+(?!(?:and|then|also)\b)\w)"
    r"|(?<=s)['’](?=\s+and\s+[\w-]+['’]s?\s))*"
    r"['’](?=\s|[.,!?:;]|$)", re.I)
MODIFIER_PREPOSITIONS = r"on|in|with|after|before|during|for|from|at|by|about"
COORDINATORS = {"and", "&", "plus"}
PREFERENCE_NOUN = r"(?:book collecting|text messages?)"
NOUN_PHRASE = re.compile(rf"{PREFERENCE_NOUN}(?:\s+(?:{MODIFIER_PREPOSITIONS})\s+.+)?[.!?]*", re.I)
NOUN_MODIFIER = re.compile(rf"{PREFERENCE_NOUN}\s+(?:{MODIFIER_PREPOSITIONS})\b(?:\s+.*)?", re.I)
# These event names can be mistaken for the imperative “book”. An unknown
# ambiguous booking phrase still goes through the separate-request check.
BOOK_EVENT_NAME = re.compile(r"book (?:fairs?|clubs?)(?: meetings?)?[.!?]*", re.I)
PROCEDURE_KEYS = {"workflow", "process", "routine", "procedure", "steps", "sequence", "method", "checklist"}
CLAUSE_START = re.compile(
    r"(?P<link>\band\s+(?:then|after\s+that)\s+|\bafter\s+that\s+|"
    r"\b(?:and|then|also|plus|afterwards?|next)\s+|[,;&]\s*|\s[-–—]+\s+|\.\s+|\n\s*)"
    r"(?P<prefix>(?:then\s+)?(?:also\s+)?(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?)", re.I)
FOLLOW_UP = re.compile(
    r"(?:(?:send|email|text|message|schedule|book|reserve|order|create|add|delete|remove|run|ask|play|save|capture)\s+\S|"
    r"open\s+(?:my|the)\s+\S|(?P<summary>summari[sz]e\s+(?:my\s+|the\s+)?(?:meeting note|social draft)\b)|"
    r"(?:read|show)\s+(?:(?:me\s+)?(?:my|the)\s+)?"
    r"(?:(?:latest|recent)\s+)?(?:meeting notes?|social drafts?|granola notes?|tasks|calendar(?!\s+layout\b)|schedule)\b)",
    re.I,
)
GET = re.compile(r"what (?:is|are) my (" + KEY + r")[?!.]?", re.I)
EXTRA_ACTION = re.compile(r"[\n;]|\b(?:and then|also|then|send|email|schedule|reserve|book|calendar)\b", re.I)
MUSIC = re.compile(r"(?:please )?(?:play|put on|find)(?: me)? (.+?)(?: on spotify)?[.!]?", re.I)
NOTE = re.compile(r"(?:save|capture) (?:a )?(meeting note|social draft) (?:for |called |titled )?([^:\n]{1,80}):\s*([\s\S]+)", re.I)
LIST = {"show my meeting notes":"meeting note","show my social drafts":"social draft"}
LIST_PREFERENCES = {"what do you remember about me", "show my preferences", "show my saved preferences"}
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
    if not match or len(text)>200 or EXTRA_ACTION.search(text):
        return None
    if re.match(r"(?:please )?find\b",text,re.I) and (
            not re.search(r"\b(?:music|playlist|songs|beats|spotify)\b",text,re.I)
            or re.search(r"\b(?:notes?|documents?|files?|emails?)\b",text,re.I)):
        return None
    if not re.search(r"\b(?:music|playlist|spotify|jazz|lo-fi|lofi|hip hop|rock|pop|classical|instrumental|songs|beats)\b",text,re.I):
        return None
    phrase = match[1].strip()
    if re.search(r"\b(?:my|vibe|mood)\b",phrase,re.I):
        terms = words(phrase)
        music_terms = {"music", "playlist"}
        matches = []
        for key, value in state.get("preferences",{}).items():
            key_terms = words(key)
            if key_terms & music_terms and key_terms & terms and key_terms - music_terms - {"favorite"} <= terms:
                matches.append((len(key_terms & terms),key,value))
        if matches:
            phrase = min(matches,key=lambda entry:(-entry[0],entry[1]))[2]
    if EXTRA_ACTION.search(phrase):
        return "Your saved music choice includes another action. Name a mood, song, or playlist."
    return "Say to Siri: “Hey Siri, play " + phrase + " on Spotify.”"


# Suggest only from repeated standalone declarations, never from notes, health or retrieved content.
DECLARED = re.compile(r"i prefer ([^.,;?!\n]{1,100}) for (focus music|workout music|meeting length|writing style|reminder time)[.]?",re.I)


def learn(state, text):
    offer = state.pop("preference_offer", None)
    if text.casefold().rstrip(".!") in {"remember that preference","yes, remember that preference"}:
        if not offer or time()-offer["created"]>900 or offer.get("next_at")!=len(state.get("history",[])):
            return "Name the preference you want me to remember."
        return save_preference(state,offer["key"],offer["value"])
    match = DECLARED.fullmatch(text)
    if not match:
        return None
    key,value=match[2].casefold(),match[1].strip()
    if not value or not value.isprintable():
        return None
    if state.get("preferences",{}).get(key,"").casefold()==value.casefold():
        return "That is already your saved "+key+" preference."
    for previous in reversed(state.get("history",[])[:-1][-32:]):
        if previous.get("role")!="user" or not previous.get("personal_control"):
            continue
        earlier=previous["content"]
        forget=FORGET.fullmatch(earlier)
        if forget and forget[1].strip().casefold()==key:
            break
        seen=DECLARED.fullmatch(earlier)
        if seen and seen[2].casefold()==key and seen[1].strip().casefold()==value.casefold():
            state["preference_offer"]={"key":key,"value":value,"created":time(),"next_at":len(state["history"])+2}
            return f"You’ve mentioned {value} twice for {key}. Say “Remember that preference” to keep it for future requests."
    return f"I heard your preference for {key}. To keep it, say “Remember my {key} is {value}.”"


def save_preference(state,key,value):
    prefs=state.setdefault("preferences",{})
    if key not in prefs and len(prefs)>=60:
        return "Your 60 preference slots are full. Forget an old preference to add another."
    prefs[key]=value
    return "I’ll remember your "+key+"."


def has_preference_followup(text, preference):
    """Inspect each unquoted clause without removing any following clauses."""
    procedure = preference and preference[1].casefold().split()[-1] in PROCEDURE_KEYS
    source = preference[2] if preference else text
    # Keep indexes aligned so literal arguments can be read from the original utterance.
    unquoted = QUOTED_TEXT.sub(lambda match: "x" * len(match[0]), source)
    candidates = list(CLAUSE_START.finditer(unquoted))
    boundaries = []
    for index, clause in enumerate(candidates):
        if clause["link"].strip().casefold() == "next" and not clause["prefix"] and boundaries:
            previous = boundaries[-1]
            before = unquoted[previous.end():clause.start()].strip()
            if previous["link"].strip().casefold() in COORDINATORS and not previous["prefix"] and NOUN_MODIFIER.fullmatch(before):
                end = candidates[index + 1].start() if index + 1 < len(candidates) else len(source)
                after = unquoted[clause.end():end].strip()
                # Decide from the following phrase as well. “With her” alone
                # can precede either a book club or an independent instruction.
                if BOOK_EVENT_NAME.fullmatch(after) or not (
                        FOLLOW_UP.match(after) or music({}, source[clause.end():end].strip()) or
                        after.casefold().rstrip(".!?") in LIST_PREFERENCES):
                    continue
        boundaries.append(clause)
    for index, clause in enumerate(boundaries):
        tail = unquoted[clause.end():]
        end = boundaries[index + 1].start() if index + 1 < len(boundaries) else len(unquoted)
        phrase = source[clause.end():end].strip()
        if phrase.casefold().rstrip(".!?") in LIST_PREFERENCES:
            return True
        # Reuse the standalone playback grammar, including its exclusions for document searches.
        if music({}, phrase) or (end != len(source) and music({}, source[clause.end():])):
            return True
        action = FOLLOW_UP.match(tail)
        if not action:
            continue
        # A coordinated noun phrase can name a hobby. Explicit sequencing or a polite request
        # still introduces an action, and later clauses are always inspected separately.
        link = clause["link"].strip().casefold()
        if link in COORDINATORS and not clause["prefix"]:
            if NOUN_PHRASE.fullmatch(phrase):
                continue
        # A sequence inside an explicitly named procedure can describe a summary step.
        # Direct requests, including a later action in the same value, still need clarification.
        if procedure and action["summary"] and not clause["prefix"] and link in {"then", "and then"}:
            continue
        return True
    return False


def command(state, text):
    clean = text.strip()
    prefs = state.get("preferences",{})
    if re.match(r"(?:please )?(?:remember (?:that )?my |forget my )", clean, re.I):
        forget = FORGET.fullmatch(clean)
        known_key = forget and forget[1].strip().casefold() in prefs
        if not known_key and has_preference_followup(clean, SAVE.fullmatch(clean)):
            if forget:
                return ("I couldn’t match that to a saved preference. "
                        "Please tell me the preference and the other request separately.")
            return ("Please tell me the preference and the other request separately. "
                    "If the whole phrase is the value you want saved, put it in quotation marks.")
    suggestion = learn(state,clean)
    if suggestion is not None:
        return suggestion
    short = clean.casefold().rstrip(".!?")
    if short in LIST_PREFERENCES:
        return ("Saved preferences:\n"+"\n".join(f"{k}: {v}" for k,v in sorted(prefs.items()))
                if prefs else "You have no saved preferences. Try “Remember my focus music is instrumental jazz.”")
    if match := SAVE.fullmatch(clean):
        key, value = match[1].strip().casefold(), match[2].strip().removesuffix(".")
        if not value or not value.isprintable() or len(value)>200:
            return "Use a single preference of 1 to 200 characters."
        return save_preference(state,key,value)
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
        kind,title = match[1].casefold(),match[2].strip().casefold()
        by_title = {e["title"].casefold():e for e in entries if e["kind"]==kind}
        found = by_title.get(title) or by_title.get(title.rstrip(".!?"))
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
    request = text.casefold()
    entries = sorted(state.get("personal_entries",[]),key=lambda entry:len(entry["title"]),reverse=True)
    for entry in entries:
        title = re.escape(entry["title"].casefold())
        if entry["kind"] in request and re.search(r"(?<!\w)" + title + r"(?!\w)",request):
            data["selected_notebook_entry"] = entry.copy()
            break
    return data
