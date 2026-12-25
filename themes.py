"""Fixed theme definitions for sorting reviews. A review can match several themes.

Keep these the same every month: changing a rule breaks the comparison with
earlier months unless those months are counted again with the new rule.
"""

import re

THEMES = {
    "Late or failed delivery": (
        r"\blate\b|\blet\b.{0,12}(aata|aaya|deliver)|\bdelay|\bslow\b|\bwait(ed|ing)?\b"
        r"|\b\d+\s*(hours?|hrs?)\b|\b(an|one|two|three|half an) hours?\b"
        r"|(not|never|didn.?t|don.?t|no|without)\s+(been\s+|get\s+|even\s+)?(deliver|receiv\w+ (my|the) (order|food))"
        r"|mark(ed|ing)?( it)?( as)? delivered|(more|extra|long|too much) time|time pe nahi"
        r"|(multiple|two|2|another|other|more) orders?.{0,30}(rider|one|1|assign|club)|deliver\w*.{0,20}(poor|worst|pathetic|bad)"
        r"|(poor|worst|pathetic|bad)\s+deliver(y|ies)\b(?! ?(boy|man|partner|guy|person))"
    ),
    "Customer support": (
        r"support|(customer|costumer|coustomer|custmer|consumer)\W*(care|service|servise|executive)"
        r"|chat ?-?(bot|box)|\bbots?\b|\bagents?\b|no (proper )?(response|resolution|solution)"
        r"|grievance|(complain\w*|quer\w+|issue|problem)s?.{0,40}(not|no|never|without|closed|ignor|reject|nahi)"
        r"|(talk|speak|connect|reach).{0,20}(human|executive|person|anyone|someone|zomato)"
    ),
    "Refunds and cancellations": (
        r"refu?nd|re-?fund|cancel|cancl|money back|paisa? (wapas|vapas)|return (my )?money"
    ),
    "Prices, fees and offers": (
        r"pric(e|es|ing|y)\b|\bprise\b|expensive|costly|\bcostl?ier|overpric|over ?charg|\bcharg(e|es|ing)\b|\bfees?\b"
        r"|\bgst\b|\btax(es)?\b|coupon|cupon|discount|\boffers?\b|mehen?ga|mahanga|unaffordable|\brates?\b"
        r"|value for money|high cost|too much cost|waste of money|jyada paisa"
    ),
    "Wrong or missing items": (
        r"(wrong|incorrect|different|galat)\s+(\w+\s+){0,2}(order|item|food|product|dish|parcel|deliver)"
        r"|(deliver|receiv|sen[dt]|got|gave)\w*\s+(\w+\s+){0,3}(wrong|incorrect)|missing|something else"
        r"|(item|quantity).{0,20}(not (there|received|delivered)|less)|less (quantity|item)|received (only )?(1|one)\b"
        r"|non.?veg.{0,40}(instead|despite|receiv|deliver|mode)"
    ),
    "Food quality and packing": (
        r"(food|quality|taste|khana).{0,25}(bad|worst|poor|pathetic|not good|stale|cold|spoil|bekar|kharab|ghatiya|disgust)"
        r"|(bad|worst|poor|pathetic|stale|cold|spoil\w*|rotten|low|cheap)\s+(food(?! deliver| app)|quality|taste|khana)"
        r"|\bstaled?\b|spoil(ed|t)?(?! my)\b|rotten|roted|\bbasi\b|unhygien|hygien|insect|cockroach|\bhair\b|food poison|tasteless|undercook"
        r"|\bburnt\b|\bspill|\bleak|(poor|bad|worst) pack|pack(ing|aging).{0,25}(bad|poor|open|pathetic|worst)|smell|thanda|\boily\b"
    ),
    "Rider behaviour": (
        r"(rider|delivery ?(boy|man|partner|guy|person|agent|executive)s?).{0,60}"
        r"\b(rude|abus|misbehav|behav|drunk|gaali|shout|fight|scam|stole|steal|ate\b|unprofessional|extra money|refus|demand|harass|threat)"
        r"|(rude|abusive|misbehav\w*|unprofessional|worst|bad)\s+(\w+\s+){0,3}(rider|delivery ?(boy|man|partner|guy|person))"
    ),
    "Payment and cash on delivery": (
        r"\bcod\b|cash on|cash and delivery|\bcash\b|payment\s+(\w+\s+)?(fail|issue|problem|option|error|deduct|stuck)"
        r"|(fail|unable|can.?t)\w*.{0,15}pay|\bupi\b|lazy ?pay|(money|amount).{0,15}(deduct|debited)"
    ),
    "App faults and login": (
        r"crash|\bbugs?\b|glitch|\blag(s|ging)\b|\bhanging\b|log ?in|\botp\b|sign ?in|(app|it) (is )?not (work|open|load)"
        r"|not (working|opening|loading)|unable to (open|log|order|use)|technical (error|issue|glitch|problem|fault)|time ?out|wrong location|update.{0,20}(worst|bad|issue|problem)"
    ),
}

COMPILED = {name: re.compile(rule, re.I | re.S) for name, rule in THEMES.items()}


def themes_for(text):
    return [name for name, rule in COMPILED.items() if rule.search(text)]
