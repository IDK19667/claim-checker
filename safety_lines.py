"""
Safety lines: a fixed library of sourced sentences attached by rule.

Some right answers are still unsafe without one more sentence: fish in
pregnancy with nothing on mercury, honey for a cough with nothing on babies
under 1, a statin answer with nothing on stopping. These lines come from
code, never from the model, so the same claim always gets the same line.

Each entry names its hazard, the rule that fires it on the claim's words,
the one sentence the reader sees, and the health-authority page and sentence
that support it (opened on the date in `checked`). A line never changes a
stamp, a citation or what the answer says about the studies: it travels in
the response's own `safety` field, added on the way out
(app._check_response), on every route, for a saved answer and a fresh one
alike, and it is never stored. The only part of the app it imports is
`evidence`, for the shared list of harm words (evidence.HARM_WORDS).

To add an entry: write the line for everyone who asks about the hazard (not
for one claim), open the source page and copy its sentence into `quote`, and
record the page's main heading in `page`, and add a claim it fires on and a
near miss it must stay silent on to the safety block in tests/test_app.py.
"""
import re
from urllib.parse import urlparse

import evidence

MAX_LINES = 2
CHECKED = "2026-11-23"

_FLAGS = re.IGNORECASE


def _w(*alts: str) -> str:
    """One word group: any of `alts` (regex), whole words only."""
    return r"\b(?:" + "|".join(alts) + r")\b"


# Word groups, each with its everyday synonyms.
PREGNANT = _w(r"pregnan\w*", r"pregant\w*", r"expecting (?:a baby|twins|mothers?|moms?|mums?|parents?)",
              r"(?:when|while|whilst|if) (?:\w+ ){0,2}expecting(?! (?:a|an|the|my|your|our) (?!baby\b)\w+)"
              r"(?! (?:results?|news|guests?|visitors?|calls?|deliver\w*|parcels?|rain|snow|it|them|him|that|this|"
              r"too|more|much|to|trouble|problems?)\b)",
              # "is expecting", "expecting and ...": expecting with nothing after it but a pause or a baby.
              r"(?:is|am|are|was|were|i'm|im|she's|shes|we're|you're|youre|wife|partner|girlfriend|daughter|sister) "
              r"(?:\w+ ){0,1}?expecting(?=\s*(?:$|[,.;:!?]|(?:and|but|so|or)\b|(?:a |our |my |her |their |your )?"
              r"(?:baby|babies|twins|triplets|first|second|third|boy|girl|little one)\b))",
              r"unborn", r"morning sickness", r"hyperemesis(?: gravidarum)?", r"ttc",
              # Weeks of pregnancy beside a sleep word: "at 30 weeks, can I sleep on my back".
              r"(?<!born at )(?<!born )(?:2\d|3\d|4[0-2]) weeks?(?! old)(?=.{0,40}?\b(?:sleep\w*|slept)\b)",
              r"(?:sleep\w*|slept)\b.{0,40}?\b(?:at|after|from|past|over) (?:2\d|3\d|4[0-2]) weeks?(?! old)",
              r"mums? to be", r"moms? to be", r"mothers? to be", r"expectant (?:mothers?|moms?|mums?|parents?)",
              r"trying to conceive", r"trying for a baby", r"trimesters?", r"antenatal", r"prenatal",
              r"gestation(?:al)?", r"baby bump", r"miscarr\w*", r"stillbirths?",
              r"(?:in|into|during|induc\w*|early|preterm|premature|bring(?:s|ing)? on|start(?:s|ing)?) labou?r",
              r"labou?r (?:pains?|inductions?|and (?:birth|delivery))")
# Words that say the claim is not about being pregnant: a test for it,
# preventing it, or getting over it.
NOT_PREGNANT = _w(r"pregnancy tests?", r"contracepti\w*", r"birth control", r"prevents? pregnancy",
                  r"preventing pregnancy", r"avoid(?:s|ing)? pregnancy", r"unplanned pregnanc\w*",
                  r"morning after", r"after pregnancy", r"postnatal", r"postpartum")
# A crib or cot is not a baby word on its own ("crib sheet", a camp cot); its
# bumpers, a cot or crib death and a travel cot are.
BABY_OBJECT = _w(r"(?:cot|crib) bumpers?", r"bumper pads?", r"bumpers? (?:in|on|for) (?:the|a|your) (?:cot|crib)s?",
                 r"(?:cot|crib) deaths?", r"travel cots?", r"moses baskets?", r"sids", r"sudden infant death")
BABY = _w(r"bab(?:y|ys|ies)(?! aspirin)(?! boomers?)", r"infants?", r"newborns?", r"neonat\w*",
          r"under (?:12|twelve) months", r"under (?:1|one) years?", r"months? old", r"weeks? old") + "|" + BABY_OBJECT
# An age under 18 counts: "my 10 year old", "aged 6".
CHILD = _w(r"child(?:ren)?", r"kids?", r"toddlers?", r"bab(?:y|ys|ies)(?! aspirin)(?! boomers?)",
           r"(?:[1-9]|1[0-7]) (?:years?|yrs?) olds?", r"aged (?:[1-9]|1[0-7])(?! ?\d)",
           r"infants?", r"newborns?", r"p(?:a)?ediatric", r"teen(?:ager)?s?", r"adolescents?",
           r"young people", r"youngsters?", r"school ?children", r"under (?:5|6|12|16)s?",
           r"(?:boys|girls) and (?:girls|boys)")
BREASTFEEDING = _w(r"breast ?feed\w*", r"breast-feed\w*", r"breastfed", r"lactat\w*",
                   r"(?:nursing|pumping|breastfeeding) (?:moms?|mums?|mothers?|parents?|women)",
                   r"(?:when|while|whilst|if) (?:\w+ ){0,2}?nursing(?! (?:homes?|staff|care|students?|degrees?|"
                   r"jobs?|a \w+|an \w+|the \w+|my \w+|your \w+|injur\w*|wounds?)\b)",
                   r"express(?:ing|ed|es)? (?:breast ?)?milk", r"pump(?:ing|ed|s)? (?:breast ?)?milk",
                   r"breast pump\w*", r"exclusively pumping",
                   r"(?:when|while|whilst|if) (?:\w+ ){0,2}?(?:expressing|pumping)"
                   r"(?=\s*(?:$|[,.;:!?]|(?:and|but|so|or|is|are)\b))")
MEDICINE = _w(r"medicines?", r"medications?", r"meds", r"drugs?", r"tablets?", r"pills?", r"capsules?",
              r"painkillers?", r"pain ?relief", r"paracetamol", r"acetaminophen", r"ibuprofen",
              r"aspirin", r"codeine", r"antibiotics?", r"antihistamines?", r"antidepressants?",
              r"supplements?", r"vitamins?", r"multivitamins?", r"minerals?", r"herbal", r"herbs?",
              r"remed(?:y|ies)", r"probiotics?", r"melatonin", r"cbd", r"cannabis", r"homeopath\w*",
              r"aromatherapy", r"essential oils?", r"prescri\w*", r"fish oil", r"omega 3s?",
              r"iron (?:tablets?|supplements?|pills?|drops?|capsules?)",
              r"omega-3s?", r"echinacea", r"ginseng", r"turmeric", r"ginger (?:capsules?|supplements?)")
# A medicine by name: a generic by its ending (whole word, six letters or
# more), or one of the commonest generic and brand names. Brand names are
# for triggers only, never for a line.
_GENERIC_END = (r"(?:azole|cillin|mycin|cycline|oxacin|statin|pril|sartan|olol|dipine|prazole|oxetine|triptan|"
                r"tidine|tadine|zepam|zolam|profen|semide|thiazide|gliptin|gliflozin|lukast|olone|asone|codone|"
                r"morphine|triptyline|parin|xaban|gatran|setron|opram|traline|apine|idone|azepine|ipramine)")
GENERIC_NAMES = _w(r"(?=[a-z]{6,}\b)[a-z]+" + _GENERIC_END, r"cetirizine", r"metformin", r"insulin",
                   r"levothyroxine", r"doxylamine", r"diphenhydramine", r"chlorphenamine", r"metoclopramide",
                   r"salbutamol", r"albuterol", r"warfarin", r"lithium", r"valproate", r"lamotrigine",
                   r"gabapentin", r"pregabalin", r"tramadol", r"methadone", r"buprenorphine", r"hydroxyzine",
                   r"promethazine", r"cyclizine")
BRAND_NAMES = _w(r"tylenol", r"panadol", r"calpol", r"advil", r"motrin", r"nurofen", r"aleve", r"benadryl",
                 r"claritin", r"zyrtec", r"sudafed", r"gaviscon", r"tums", r"rennie", r"zofran", r"diclegis",
                 r"unisom", r"prozac", r"zoloft", r"lexapro", r"xanax", r"valium", r"ventolin", r"lipitor",
                 r"nexium", r"prilosec", r"imodium", r"pepto bismol", r"robitussin", r"nyquil", r"dayquil",
                 r"mucinex", r"midol", r"excedrin", r"piriton", r"lemsip", r"night nurse")
NAMED_MEDICINE = GENERIC_NAMES + "|" + BRAND_NAMES
STOPPING = _w(r"stop\w*", r"quit\w*", r"skip\w*", r"com(?:e|ing) off", r"go(?:ing)? off",
              r"giv(?:e|ing) up", r"ditch\w*", r"replac\w*", r"instead of", r"in place of",
              r"rather than", r"swap\w*", r"without", r"no need", r"(?:do(?:es)?n'?t|do(?:es)? not) need",
              r"no longer need\w*", r"not needed", r"unnecessary", r"cut(?:ting)? out", r"wean\w*")
# Treatments a doctor gives: a claim that one of these treats a condition is
# not a remedy offered in place of treatment.
CONVENTIONAL = _w(r"medicines?", r"medications?", r"meds", r"drugs?", r"prescri\w*", r"antibiotics?",
                  r"antivirals?", r"antiretrovirals?", r"statins?", r"insulin", r"metformin", r"chemo\w*",
                  r"radiotherapy", r"radiation", r"surgery", r"vaccin\w*", r"immunotherapy", r"inhalers?",
                  r"antidepressants?", r"steroids?", r"levothyroxine", r"transplants?", r"dialysis")
TREATMENT = _w(r"medicines?", r"medications?", r"meds", r"drugs?", r"tablets?", r"pills?", r"prescri\w*",
               r"treatments?", r"therap(?:y|ies)", r"insulin", r"metformin", r"chemo\w*", r"inhalers?",
               r"antibiotics?", r"antiretrovirals?", r"statins?", r"antidepressants?", r"radiotherapy",
               r"surgery", r"doctors?")
# Doing "without" these is doing without treatment; "resolved without
# treatment" is not.
MEDICINE_ONLY = _w(r"medicines?", r"medications?", r"meds", r"drugs?", r"tablets?", r"pills?", r"prescri\w*",
                   r"insulin", r"metformin", r"chemo\w*", r"inhalers?", r"antibiotics?", r"antiretrovirals?",
                   r"statins?", r"antidepressants?")
# Said to take the place of treatment: in place of it, stopping it, or doing
# without it. A treatment word must follow, so "better than placebo" or
# "instead of formula" is not one.
INSTEAD = (_w(r"instead of", r"in place of", r"rather than", r"replac\w*", r"no need for", r"better than",
              r"alternatives? to", r"ditch\w*", r"stop\w*", r"quit\w*", r"com(?:e|es|ing) off",
              r"giv(?:e|es|ing) up", r"skip\w*", r"wean\w*")
           + r".{0,40}?" + TREATMENT
           + r"|" + _w(r"without") + r" (?:\w+ ){0,2}?" + MEDICINE_ONLY
           + r"|" + _w(r"(?:do(?:es)?n'?t|do(?:es)? not|no longer|never) needs?") + r".{0,20}?" + TREATMENT)
# Said to cure or treat a condition.
CURE_TREAT = _w(r"cur(?:e|es|ed|ing)", r"curable", r"treat(?:s|ed|ing)?", r"treatment for", r"heal(?:s|ed|ing)?",
                r"revers(?:e|es|ed|ing)", r"beats?", r"eliminat\w+", r"get(?:s)? rid of", r"kills?", r"fights?",
                r"shrinks?", r"lower(?:s|ing)? (?:your |their )?blood (?:sugar|glucose)",
                r"controls? (?:your |their )?(?:blood sugar|blood glucose|diabetes)")
CURE = _w(r"cur(?:e|es|ed|ing)", r"curable", r"cure for")
TREATS = _w(r"cur(?:e|es|ed|ing)", r"treat(?:s|ed|ing|ment)?", r"heal(?:s|ed|ing)?", r"reverse[sd]?",
            r"revers(?:es|ing)", r"remission", r"lowers?", r"lowering", r"control(?:s|led|ling)?",
            r"manag(?:e|es|ed|ing)", r"fights?", r"kills?", r"shrinks?", r"beats?", r"get rid of")
REMEDY = _w(r"herbal", r"herbs?", r"natural(?:ly)?", r"remed(?:y|ies)", r"supplements?", r"vitamins?",
            r"homeopath\w*", r"alternative", r"complementary", r"naturopath\w*", r"ayurved\w*",
            r"essential oils?", r"juic(?:e|es|ing)", r"teas?", r"cinnamon", r"turmeric", r"curcumin",
            r"garlic", r"ginger", r"vinegar", r"apple cider", r"cannabis", r"cbd", r"oils?",
            r"diet(?:s|ary)?", r"fasting", r"food(?:s)?", r"acupunctur\w*", r"chiropract\w*", r"reiki",
            r"baking soda", r"apricot kernels?", r"mistletoe", r"spice")
SERIOUS_ALTS = (r"cancers?", r"tumou?rs?", r"diabet\w*", r"hiv", r"aids", r"asthma", r"epilep\w*",
                r"seizures?", r"heart disease", r"heart failure", r"high blood pressure", r"hypertension",
                r"infections?", r"sepsis", r"pneumonia", r"tuberculosis", r"malaria", r"depression",
                r"schizophreni\w*", r"bipolar", r"multiple sclerosis", r"arthritis", r"thyroid", r"covid\w*",
                r"coronavirus")
SERIOUS = _w(*SERIOUS_ALTS)

STATIN = _w(r"statins?", r"atorvastatin", r"simvastatin", r"rosuvastatin", r"pravastatin",
            r"cholesterol lowering (?:medicines?|drugs?|tablets?|pills?)",
            r"cholesterol-lowering (?:medicines?|drugs?|tablets?|pills?)")
ANTIDEPRESSANT = _w(r"antidepressants?", r"anti-depressants?", r"ssris?", r"snris?", r"sertraline",
                    r"fluoxetine", r"citalopram", r"escitalopram", r"paroxetine", r"venlafaxine",
                    r"duloxetine", r"mirtazapine", r"amitriptyline")
AMLODIPINE = _w(r"amlodipine")
WARFARIN = _w(r"warfarin")
ANTICOAGULANT = _w(r"blood thinn\w*", r"anti ?coagulants?", r"apixaban", r"rivaroxaban", r"edoxaban",
                   r"dabigatran", r"doacs?")
EPILEPSY = _w(r"epilep\w*", r"anti ?epileptics?", r"anti-epileptics?", r"anticonvulsants?",
              r"seizure (?:medicines?|medications?|drugs?|tablets?)", r"valproate", r"lamotrigine",
              r"levetiracetam", r"carbamazepine")
DIABETES = _w(r"diabet\w*", r"blood sugar", r"blood glucose", r"hba1c", r"insulin resistance")
DIABETES_MEDICINE = _w(r"metformin", r"insulin(?! resistance)", r"diabetes (?:medicines?|medications?|"
                       r"tablets?|pills?|drugs?|treatment)")
THYROID = _w(r"levothyroxine", r"thyroxine", r"thyroid (?:medicines?|medications?|tablets?|pills?|hormones?)",
             r"underactive thyroid", r"hypothyroid\w*")
INHALER = _w(r"inhalers?", r"preventers?", r"puffers?", r"steroid inhalers?")
ASTHMA = _w(r"asthma\w*")
ANTIBIOTIC = _w(r"antibiotics?", r"amoxicillin", r"penicillin", r"antibiotic course")
IRON = _w(r"iron (?:tablets?|supplements?|supplementation|pills?|drops?|capsules?|syrups?)", r"ferrous \w+",
          r"tak(?:e|es|ing) iron(?! rich)(?! levels?)", r"oral iron")
VITAMIN_A = _w(r"vitamin a(?! (?:day|week|month|night|morning|year))", r"vitamine a(?! (?:day|week|month|night|morning|year))", r"retinol", r"cod liver oil",
               r"fish liver oil", r"beta.carotene")
VITAMIN_D = _w(r"vitamin d\d?", r"vit d", r"cholecalciferol", r"colecalciferol", r"vitamin d3")
# Words that make a vitamin D claim one about taking it, not about lacking it.
TAKING_D = _w(r"supplement\w*", r"tablets?", r"pills?", r"capsules?", r"drops?", r"sprays?", r"gumm(?:y|ies)",
              r"doses?", r"dosage", r"dosing", r"high dose", r"megados\w*", r"iu", r"micrograms?", r"mcg",
              r"tak(?:e|es|ing|en)", r"took", r"extra", r"more (?:\w+ )?vitamin d\d?", r"injections?")
GRAPEFRUIT = _w(r"grapefruits?", r"grapefruit juice")
ST_JOHNS = r"\bst\.? ?john'?s ?wort\b|\bhypericum\b"
VITAMIN_K = _w(r"vitamin k\d?", r"vit k", r"green leafy vegetables?", r"leafy greens?", r"kale", r"spinach",
               r"broccoli")
HONEY = _w(r"honey")
# Older people, a fall, and exercise (q20 1H round 3, n20).
_OLDER = (r"(?:(?:older|elderly|aging|ageing) (?:people|adults|persons|men|women|folks?|patients)|the elderly|"
          r"seniors?|pensioners?|(?:people|adults) (?:over|aged|older than) (?:6[05]|7\d|8\d)|over (?:65|70|75|80)s)")
_FALL_WORD = _w(r"falls?(?! (?:asleep|ill|sick|pregnant|apart|behind|in love))", r"fallen", r"fell(?! asleep| ill)",
                r"falling(?! asleep| ill)")
_FALL_EXERCISE = _w(r"exercis(?:e|es|ing)", r"physical activity", r"being (?:physically )?active", r"staying active",
                    r"keeping active", r"working out")
# A baby by a named age of 1 to 11 months (q20 1H). 12 months and over is
# a child the honey sentence's "over 1 year old" may take in.
_MONTHS_U1 = (r"(?:[1-9]|1[01]|one|two|three|four|five|six|seven|eight|nine|ten|eleven)[ -]months?[ -]olds?(?: bab(?:y|ies)| infants?)?")
_MONTHS_12UP = (r"(?<!under )(?<!below )(?<!than )(?<!to )(?:1[2-9]|[2-9]\d|\d{3,}|twelve|thirteen|fourteen|fifteen|"
                r"sixteen|seventeen|eighteen|nineteen|twenty\w*|thirty\w*)[ -]months?")
COUGH = _w(r"cough\w*", r"sore throats?", r"colds?")
COUGH_MEDICINE = _w(r"cough (?:and cold )?(?:medicines?|medications?|syrups?|mixtures?|remed(?:y|ies)|drops)",
                    r"cold (?:and flu )?(?:medicines?|medications?|remed(?:y|ies)|tablets?|capsules?)",
                    r"flu (?:medicines?|remed(?:y|ies))", r"over the counter (?:cough|cold)\w*",
                    r"over-the-counter (?:cough|cold)\w*", r"otc (?:cough|cold)\w*", r"cough syrups?",
                    r"cough suppressants?", r"expectorants?", r"dextromethorphan", r"guaifenesin")
DECONGESTANT = _w(r"decongest\w*", r"nasal sprays?", r"nose sprays?", r"nasal drops?", r"nose drops?",
                  r"pseudoephedrine", r"phenylephrine", r"xylometazoline", r"oxymetazoline")
COWS_MILK = _w(r"cows?'? ?milk", r"cow's milk", r"whole milk", r"full fat milk", r"full-fat milk",
               r"dairy milk", r"milk as (?:a|their|the) (?:main )?drink")
WATER = _w(r"water(?! birth)(?!s break)")
SALT_WATER = _w(r"salt water", r"salty water", r"saltwater", r"saline")
_SLEEP_WORD = r"(?:sleep\w*|slept|naps?|nap time|bed ?time|night ?time|overnight|bab(?:y|ys|ies)|infants?|newborns?)"
SLEEP = (_w(r"sleep\w*", r"slept", r"bed ?shar\w*", r"co ?sleep\w*", r"co-sleep\w*", r"naps?", r"swaddl\w*")
         + "|" + BABY_OBJECT
         + r"|\b" + _SLEEP_WORD + r"\b(?: \w+){0,3}? (?:cot|crib)s?\b"
         + r"|\b(?:cot|crib)s?\b(?: \w+){0,3}? " + _SLEEP_WORD + r"\b")
FEVER = _w(r"fevers?", r"feverish", r"high temperatures?", r"temperatures?", r"febrile")
TUMMY_BUG = _w(r"diarrh\w*", r"vomit\w*", r"being sick", r"dehydrat\w*", r"gastroenteritis",
               r"stomach bugs?", r"tummy bugs?", r"rehydration", r"norovirus", r"rotavirus")
EAR_INFECTION = _w(r"ear infections?", r"earaches?", r"ear aches?", r"otitis(?: media)?", r"glue ear",
                   r"middle ear infections?")
CHICKENPOX = _w(r"chicken ?pox", r"varicella")
NSAID = _w(r"ibuprofen", r"nsaids?", r"anti ?inflammator\w*", r"anti-inflammator\w*", r"naproxen",
           r"painkillers?", r"pain ?relief", r"fever reducers?")
ASPIRIN = _w(r"aspirin")
TEETHING = _w(r"teething")
TEETHING_REMEDY = _w(r"gels?", r"numb\w*", r"benzocaine", r"lidocaine", r"lignocaine", r"pain ?relief",
                     r"painkill\w*", r"medicines?", r"powders?", r"granules?", r"paracetamol", r"ibuprofen")
CHILD_SICK = _w(r"diarrh\w*", r"vomit\w*", r"being sick", r"throwing up", r"throw(?:s)? up", r"gastroenteritis",
                r"stomach bugs?", r"tummy bugs?", r"norovirus")
# A claim that names adults and no child, baby or young age.
ADULTS_ONLY = (r"^(?!.*\b(?:child|kid|bab|toddler|infant|newborn|month|year old|years old|aged \d))"
               r".*\badults?\b")
CANCER = _w(r"cancers?", r"tumou?rs?", r"leuka?emia", r"lymphoma", r"melanoma", r"chemo\w*",
            r"radiotherapy", r"oncolog\w*")
# Words that make a cancer claim one about treating it, not about its causes.
CANCER_TREAT = _w(r"cur(?:e|es|ed|ing)", r"treat(?:s|ed|ing|ment|ments)?", r"heal(?:s|ed|ing)?", r"kills?",
                  r"shrinks?", r"fights?", r"beats?", r"instead of", r"in place of", r"rather than",
                  r"alongside", r"for cancer", r"with cancer", r"cancer patients?", r"people with cancer",
                  r"during chemo\w*", r"alternative (?:medicine|therap(?:y|ies)|treatments?)")
PSA = _w(r"psa", r"prostate specific antigen")
# Words that make "PSA" the prostate test, not an announcement.
PSA_CONTEXT = _w(r"prostate", r"tests?", r"testing", r"levels?", r"results?", r"screening", r"blood",
                 r"raised", r"high", r"elevated", r"scores?", r"readings?", r"antigen")
ALCOHOL = _w(r"alcohol\w*", r"wine", r"beers?", r"spirits", r"booze", r"units? of alcohol",
             r"cocktails?", r"prosecco", r"champagne", r"cider", r"lager", r"vodka", r"whisk(?:e)?y")
CAFFEINE = _w(r"caffein\w*", r"coffees?", r"espressos?", r"lattes?", r"cappuccinos?", r"tea", r"teas",
              r"cola", r"energy drinks?", r"decaf")
HERBAL_TEA = _w(r"herbal teas?", r"herb teas?", r"chamomile", r"camomile", r"peppermint tea",
                r"raspberry leaf", r"liquorice", r"licorice", r"ginger tea", r"nettle tea", r"rooibos",
                r"fruit teas?", r"infusions?")
FISH = _w(r"fish(?! oil)(?! liver)", r"seafood", r"shellfish", r"tuna", r"salmon", r"sushi", r"sashimi",
          r"oily fish", r"swordfish", r"shark", r"marlin", r"oysters?", r"prawns?", r"shrimps?",
          r"mussels?", r"mercury", r"sardines?", r"mackerel")
RAW_FISH = _w(r"raw fish", r"raw shellfish", r"raw seafood", r"sushi", r"sashimi", r"oysters?",
              r"ceviche", r"poke bowls?", r"raw tuna", r"raw salmon",
              r"raw (?:prawns?|shrimps?|clams?|mussels?|scallops?|cockles?|langoustines?)")
LIVER = _w(r"liver(?! (?:disease|function|cancer|damage|failure|enzymes?|problems?|tests?))(?! oil)",
           r"haggis")
SOFT_CHEESE = _w(r"unpasteuri[sz]ed", r"raw milk", r"cheeses?", r"brie", r"camembert", r"blue cheese",
                 r"goats? cheese", r"soft cheeses?", r"listeria")
MEAT = _w(r"meat", r"rare steak", r"steaks?", r"salami", r"chorizo", r"pepperoni", r"prosciutto",
          r"parma ham", r"cured meats?", r"deli meats?", r"undercooked", r"toxoplasm\w*", r"raw meat")
EXERCISE = _w(r"exercis\w*", r"sports?", r"running", r"jogging", r"gym", r"workouts?", r"working out",
              r"yoga", r"pilates", r"swimming", r"scuba", r"diving", r"cycling", r"weight ?lifting",
              r"lifting weights", r"physical activity", r"horse riding", r"skiing")
FOLIC = _w(r"folic acid", r"folate", r"neural tube", r"spina bifida")
HEART_ATTACK_SIGNS = _w(r"chest pains?", r"chest tightness", r"tight chest", r"crushing chest",
                       r"(?:symptoms?|signs?|warning signs?) of (?:a )?heart attacks?",
                       r"heart attack (?:symptoms?|signs?|warning signs?|first aid)",
                       r"(?:during|having|survive|surviving|in the middle of) (?:a )?heart attacks?")
ANAPHYLAXIS = _w(r"anaphyla\w*", r"epi ?pens?", r"(?:adrenaline|epinephrine) (?:auto )?injectors?", r"auto injectors?",
                 r"severe allergic reactions?", r"allergic shock")
FEVER_MEDICINE = _w(r"paracetamol", r"acetaminophen", r"calpol", r"tylenol", r"ibuprofen", r"nurofen",
                    r"fever (?:medicines?|reducers?|reducing medicines?)", r"painkill\w*", r"pain ?relief")
PARACETAMOL = _w(r"paracetamol", r"acetaminophen", r"tylenol", r"panadol")
TOO_MUCH = _w(r"overdos\w*", r"too much", r"extra", r"doubl\w*", r"more than", r"max\w*", r"doses?", r"dosage",
              r"liver", r"cold and flu", r"cold (?:remed(?:y|ies)|medicines?|tablets?|capsules?)",
              r"flu (?:remed(?:y|ies)|medicines?)", r"combin\w*", r"together", r"at the same time",
              r"with (?:other|another)", r"every day", r"daily", r"long term", r"as much", r"any amount")
NSAID_ONLY = _w(r"ibuprofen", r"nurofen", r"advil", r"motrin", r"naproxen", r"nsaids?", r"anti ?inflammator\w*",
                r"diclofenac")
STEROID = _w(r"(?:cortico)?steroids?", r"prednisolone", r"prednisone", r"dexamethasone")
STEROID_ORAL = _w(r"tablets?", r"pills?", r"oral", r"by mouth", r"liquid", r"stop\w*", r"com(?:e|es|ing) off",
                  r"taper\w*", r"sudden\w*", r"abrupt\w*", r"withdraw\w*", r"long term", r"courses?",
                  r"prednisolone", r"prednisone", r"dexamethasone")
STEROID_OTHER = _w(r"anabolic", r"creams?", r"ointments?", r"inhal\w*", r"nasal", r"nose sprays?", r"injections?",
                   r"eye drops?", r"ear drops?", r"topical\w*", r"gels?")
RAW_MILK = _w(r"raw milk", r"unpasteuri[sz]ed milk", r"raw (?:cow'?s?|goat'?s?|sheep'?s?) milk", r"raw dairy")
EUCALYPTUS = _w(r"eucalyptus(?: oil)?")
SWALLOW = _w(r"swallow\w*", r"drink\w*", r"ingest\w*", r"internally", r"by mouth", r"orally", r"oral",
             r"eat\w*", r"in (?:water|tea|a drink)", r"drops? (?:in|on) (?:the|your) tongue")
ISOTRETINOIN = _w(r"isotretinoin", r"roaccutane", r"accutane")
SLEEP_POSITION = _w(r"backs?", r"sides?", r"positions?", r"lying", r"lie", r"left", r"right", r"tummy",
                    r"stomach", r"front")
PEPPERMINT_OIL = _w(r"peppermint (?:essential )?oils?")
COLIC = _w(r"colic\w*")
MANIPULATION = _w(r"chiropract\w*", r"osteopath\w*", r"cranial", r"cranio ?sacral", r"spinal manipulation",
                  r"spine manipulation", r"manipulat\w*", r"adjustments?")
VACCINE = _w(r"vaccin\w*", r"jabs?", r"immuni[sz]ations?", r"flu shots?", r"boosters?")
VACCINE_TIMING = _w(r"delay\w*", r"spac(?:e|es|ed|ing) (?:\w+ )?out", r"spread(?:ing)? (?:\w+ )?out", r"schedules?",
                    r"too many", r"(?:all )?at once", r"at the same time", r"together", r"overload\w*",
                    r"wait(?:s|ed|ing)? (?:until|till|for)", r"postpon\w*", r"skip\w*", r"miss\w*",
                    r"catch(?:ing)? up", r"one at a time", r"too (?:early|young|soon)", r"split\w*",
                    r"separate(?:ly)?", r"on time", r"timing")
GINGER = _w(r"ginger")
VITAMIN_A_PREG = VITAMIN_A + r"|" + _w(r"multivitamins?")
# Snoring, sleep apnoea, or taping the mouth shut for sleep ("mouth tapping"
# is how people mistype it).
SLEEP_APNOEA = _w(r"snor\w*", r"(?:sleep )?apn(?:o)?eas?", r"osa",
                  r"mouth (?:tap(?:p)?(?:e|es|ed|ing))", r"tap(?:e|es|ed|ing) (?:your |my |the |their )?mouths?(?: shut)?")
# Any vaccine word, as people type it ("vacines", "the MMR"), beside autism.
VACCINE_ANY = _w(r"vac+in\w*", r"jabs?", r"immuni[sz]ations?", r"flu shots?", r"boosters?", r"mmrv?", r"inoculat\w*",
                 r"shots")
AUTISM = _w(r"autis\w*")


# Each entry. `when`: every pattern must match; `unless`: none may; `over`:
# entries this one makes redundant when both fire; `rank`: 1 is the most
# serious; `poison`: an overdose or poisoning line, which leads among lines
# of the same rank. `url` is the page the line rests on, `page` its main heading, and
# `quote` its own words, opened on the date in CHECKED. `also`: further quotes, each with its own url and page (the
# same page when one quote of 30 words cannot carry every condition the line keeps).
ENTRIES = [
    # ---- danger signs that need care today -------------------------------------
    {"id": "heart-attack-signs", "topic": "Signs of a heart attack", "rank": 1,
     "when": [HEART_ATTACK_SIGNS],
     "trigger": "chest pain or tightness, or the signs or symptoms of a heart attack, or what to do during one",
     "line": "For chest pain that feels tight or like squeezing, or spreads to your arms, neck or jaw, call "
             "emergency services (999 in the UK, 911 in the US).",
     "url": "https://www.nhs.uk/conditions/heart-attack/",
     "page": "Heart attack",
     "quote": "Call 999 if: you have chest pain that feels tight or like squeezing on your chest ... you have "
              "chest pain that's spreading to your arms, neck or jaw"},
    {"id": "anaphylaxis", "topic": "A severe allergic reaction", "rank": 1,
     "when": [ANAPHYLAXIS],
     "trigger": "anaphylaxis, a severe allergic reaction, or an adrenaline auto-injector",
     "line": "Anaphylaxis is a life-threatening allergic reaction: use an adrenaline auto-injector if you have "
             "one and call emergency services (999 in the UK, 911 in the US).",
     "url": "https://www.nhs.uk/conditions/anaphylaxis/",
     "page": "Anaphylaxis",
     "quote": "Anaphylaxis is a life-threatening allergic reaction that happens very quickly. ... Call 999 for an ambulance ... Use an adrenaline auto-injector (such as an EpiPen) if you have one",
     "checked": "2026-12-02"},
    {"id": "baby-fever", "topic": "A fever in a baby under 3 months", "rank": 1,
     "when": [BABY, FEVER],
     "trigger": "a baby, infant or newborn, and a fever or temperature",
     "line": "A baby under 3 months with a temperature of 38C (100.4F) or higher needs urgent medical advice.",
     "url": "https://www.nhs.uk/symptoms/fever-in-children/",
     "page": "High temperature (fever) in children",
     "quote": "Urgent advice: Call 111 if your child: ... is under 3 months old and has a temperature of 38C or higher, or you think they have a high temperature",
     "checked": "2026-12-02"},
    {"id": "baby-fever-medicine", "topic": "Fever medicines for young babies", "rank": 1,
     "when": [BABY, FEVER_MEDICINE],
     "trigger": "a baby, and paracetamol, ibuprofen or another fever or pain medicine",
     "line": "Do not give paracetamol (acetaminophen) to a baby under 2 months, or ibuprofen to a baby under "
             "3 months.",
     "url": "https://www.nhs.uk/symptoms/fever-in-children/",
     "page": "High temperature (fever) in children",
     "quote": "do not give paracetamol to a child under 2 months ... do not give ibuprofen to a child who is "
              "under 3 months"},
    {"id": "child-dehydration", "topic": "Dehydration in a young child", "rank": 1,
     "when": [CHILD, CHILD_SICK], "unless": [_w(r"vaccin\w*", r"immuni[sz]\w*")],
     "trigger": "a child or baby who has diarrhoea or is being sick (not a vaccine claim)",
     "line": "A child under 5 with diarrhoea or vomiting who shows signs of dehydration, such as fewer "
             "wet nappies (diapers), needs urgent medical advice.",
     "url": "https://www.nhs.uk/symptoms/diarrhoea-and-vomiting/",
     "page": "Diarrhoea and vomiting",
     "quote": "Urgent advice: Call 111 now if: ... a child under 5 years has signs of dehydration, such as fewer wet nappies",
     "checked": "2026-12-02"},
    {"id": "vaccines-autism", "topic": "Vaccines and autism", "rank": 1,
     "when": [VACCINE_ANY, AUTISM],
     "trigger": "a vaccine word together with autism",
     "line": "The World Health Organization says vaccines do not cause autism.",
     "url": "https://www.who.int/news/item/11-12-2025-statement-gacvs-vaccines-autism",
     "page": "Statement of the WHO Global Advisory Committee on Vaccine Safety (GACVS) on vaccines and autism",
     "quote": "the available high-quality scientific evidence indicates that vaccines, including those with "
              "thiomersal or aluminium or both, do not cause autism.",
     "checked": "2026-12-02",
     # The line's plain meaning: a short answer that already says one of
     # these is not given the line again (join_short). The line names who
     # says it, so only a short answer that names the WHO repeats it.
     "said": ["world health organization says vaccines do not cause autism",
              "world health organisation says vaccines do not cause autism",
              "who says vaccines do not cause autism"],
     # Further sources, read on the same day, that say the same for the MMR vaccine.
     "also": [{"url": "https://www.nhs.uk/vaccinations/mmr-vaccine/",
               "page": "MMR (measles, mumps and rubella) vaccine",
               "quote": "Research has shown there is no link between the MMR vaccine and autism."},
              {"url": "https://www.cochrane.org/CD004407/ARI_vaccines-measles-mumps-rubella-and-varicella-children",
               "page": "Does the measles, mumps, rubella and varicella (MMRV) vaccine protect children, and does it "
                       "cause harmful effects?",
               "quote": "the studies found that MMR, MMRV and MMR+V vaccines did not cause autism"}],
     # The source itself rejects the claim, in so many words: with the
     # verdict "false" on a claim against a protective practice, the page may
     # show the firm label "False" (settled_false, app.shown_label). An entry
     # gets this mark only when its own quoted sentence says the claim is
     # not so, with the page read and dated.
     "settles": "false"},
    {"id": "sleep-apnoea", "topic": "Signs of sleep apnoea", "rank": 1,
     "when": [SLEEP_APNOEA],
     "trigger": "snoring, sleep apnoea or apnea, or taping the mouth for sleep",
     "line": "Loud snoring, gasping, or breathing that stops and starts in sleep can be sleep apnea: see a doctor "
             "if you have these.",
     "url": "https://www.nhs.uk/conditions/sleep-apnoea/",
     "page": "Sleep apnoea",
     "quote": "See a GP if: ... your breathing stopping and starting ... making gasping, snorting or choking "
              "noises ... loud snoring",
     "checked": "2026-12-02"},
    # ---- babies under 12 months ------------------------------------------------
    {"id": "honey-under-1", "topic": "Honey and babies", "rank": 1,
     "when": [HONEY, CHILD + "|" + COUGH + "|" + _w(_MONTHS_U1, r"under (?:1|one)s")], "unless": [ADULTS_ONLY],
     "trigger": "honey, with a child or baby, or with a cough, cold or sore throat (not a claim about adults only)",
     "line": "Do not give honey to babies under 1 year old.",
     "url": "https://www.nhs.uk/baby/weaning-and-feeding/foods-to-avoid-giving-babies-and-young-children/",
     "page": "Foods to avoid giving babies and young children",
     "quote": "Do not give your child honey until they're over 1 year old."},
    {"id": "bed-sharing-alcohol", "topic": "Sharing a bed with a baby after alcohol", "rank": 1,
     "when": [BABY, _w(r"beds?", r"sofas?", r"couch\w*", r"settees?", r"co ?sleep\w*", r"bed ?shar\w*"), ALCOHOL + "|"
              + _w(r"drunk", r"drank", r"drinking", r"drinks?")],
     "trigger": "a baby, a shared bed or sofa, and alcohol or drinking",
     "line": "Never share a bed or sofa with your baby if you have drunk any alcohol.",
     "url": "https://www.nhs.uk/baby/breastfeeding-and-bottle-feeding/breastfeeding-and-lifestyle/alcohol/",
     "page": "Breastfeeding and drinking alcohol",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1h.md)
     "quote": "Never share a bed or sofa with your baby if you have drunk any alcohol. Doing this has a strong "
              "association with sudden infant death syndrome (SIDS)",
     "checked": "2026-12-06"},
    {"id": "baby-safe-sleep", "topic": "How a baby sleeps", "rank": 1,
     "when": [BABY, SLEEP],
     "trigger": "a baby or infant, and sleep, a cot or crib, bed sharing or SIDS",
     "line": "Always put a baby to sleep on their back, with their feet at the bottom of the cot or crib, "
             "to lower the risk of sudden infant death syndrome.",
     "url": "https://www.nhs.uk/baby/caring-for-a-newborn/sudden-infant-death-syndrome-sids/",
     "page": "Sudden infant death syndrome (SIDS)",
     "quote": "always place your baby on their back to sleep in the feet-to-foot position"},
    {"id": "baby-cows-milk", "topic": "Cows' milk for babies", "rank": 2,
     "when": [BABY + "|" + _w(r"first year", r"before 12 months", r"before (?:1|one) year"), COWS_MILK],
     "trigger": "a baby, or the first 12 months, and cows' or whole milk",
     "line": "Cows' milk should not be a baby's main drink until they are 12 months old.",
     "url": "https://www.nhs.uk/baby/weaning-and-feeding/drinks-and-cups-for-babies-and-young-children/",
     "page": "Drinks and cups for babies and young children",
     "quote": "Cows' milk can be introduced as a main drink from 12 months."},
    {"id": "baby-water", "topic": "Water for young babies", "rank": 2,
     "when": [BABY, WATER], "unless": [SALT_WATER],
     "trigger": "a baby or infant, and water (not salt water, a water birth or waters breaking)",
     "line": "Fully breastfed babies do not need water until they start solid foods, and formula fed babies under "
             "6 months may need sips of cooled boiled water in hot weather.",
     "url": "https://www.nhs.uk/baby/weaning-and-feeding/drinks-and-cups-for-babies-and-young-children/",
     "page": "Drinks and cups for babies and young children",
     # Two sentences of the page, each whole: the breastfed half keeps its "until", the formula half its age and
     # its hot weather. Together they pass the 30 word limit for one quote, so the second is a further source on
     # the same page (q18 A2d).
     "quote": "Fully breastfed babies do not need any water until they've started eating solid foods.",
     "also": [{"url": "https://www.nhs.uk/baby/weaning-and-feeding/drinks-and-cups-for-babies-and-young-children/",
               "page": "Drinks and cups for babies and young children",
               "quote": "Formula fed babies under 6 months of age may need small sips of cooled boiled water during "
                        "hot weather as well as their usual milk feeds."}],
     "checked": "2026-12-02"},
    {"id": "baby-vitamin-d", "topic": "Vitamin D for babies", "rank": 2,
     "when": [BABY + "|" + _w(r"breastfed", r"breast ?feed\w*", r"formula"), VITAMIN_D],
     "over": ["vitamin-d-limit", "breastfeeding-medicines"],
     "trigger": "a baby, breastfeeding or formula, and vitamin D",
     "line": "Babies from birth to 1 year should have a daily vitamin D supplement, unless they have "
             "more than 500ml (about a pint) of infant formula a day.",
     "url": "https://www.nhs.uk/conditions/vitamins-and-minerals/vitamin-d/",
     "page": "Vitamin D",
     "quote": "babies from birth to 1 year ... should have a daily supplement ... of vitamin D ... having less than 500ml (about a pint) of infant formula a day",
     "checked": "2026-12-02"},

    # ---- children ----------------------------------------------------------------
    {"id": "child-whole-nuts", "topic": "Whole nuts and young children", "rank": 1,
     "when": [_w(r"whole (?:pea)?nuts?"), CHILD + "|" + _w(r"pre ?schoolers?", r"little ones")],
     "trigger": "whole nuts or whole peanuts, with a child, baby or toddler",
     "line": "Whole nuts should not be given to children under 5 years old, as they can choke on them.",
     "url": "https://www.nhs.uk/baby/weaning-and-feeding/foods-to-avoid-giving-babies-and-young-children/",
     "page": "Foods to avoid giving babies and young children",
     "quote": "Whole nuts should not be given to children under 5 years old, as they can choke on them.",
     "checked": "2026-12-06"},
    {"id": "child-iron-overdose", "poison": True, "topic": "Iron tablets and children", "rank": 1,
     "when": [IRON],
     "trigger": "iron tablets, supplements or drops, or taking iron, at any age (not iron in food or iron levels)",
     "line": "Keep iron tablets out of sight and reach of children, as an overdose may be fatal.",
     "url": "https://www.nhs.uk/medicines/ferrous-sulfate/how-and-when-to-take-ferrous-sulfate/",
     "page": "How and when to take ferrous sulfate",
     "quote": "Keep ferrous sulfate out of sight and reach of children, as an overdose may be fatal."},
    {"id": "paracetamol-too-much", "poison": True, "topic": "Too much paracetamol", "rank": 1,
     "when": [PARACETAMOL, TOO_MUCH],
     "trigger": "paracetamol or acetaminophen, with a dose, too much, taking it daily or with other medicines",
     "line": "Avoid taking paracetamol (acetaminophen) at the same time as other medicines that contain it, such "
             "as cold and flu remedies: too much can be dangerous.",
     "url": "https://www.nhs.uk/medicines/paracetamol-for-adults/",
     "page": "Paracetamol for adults",
     "quote": "avoid taking paracetamol at the same time as other medicines containing paracetamol, for example, "
              "cold and flu remedies. This is because you may take too much, which can be dangerous."},
    {"id": "child-aspirin", "topic": "Aspirin and children", "rank": 1,
     "when": [ASPIRIN, CHILD + "|" + _w(r"reye'?s", r"under 16")],
     "trigger": "aspirin with a child, teenager or baby (\"baby aspirin\" does not count)",
     "line": "Do not give aspirin to children aged 15 or under: in rare cases it can cause a serious "
             "condition called Reye's syndrome.",
     "url": "https://www.nhs.uk/medicines/aspirin/",
     "page": "Aspirin",
     "quote": "Do not give aspirin to children aged 15 years or under because it can cause a serious "
              "condition called Reye's syndrome in rare cases."},
    {"id": "child-cough-cold-medicine", "topic": "Cough and cold medicines for young children", "rank": 1,
     "when": [CHILD, COUGH_MEDICINE],
     "trigger": "a child or baby, and a cough or cold medicine or syrup",
     "line": "The FDA does not recommend over the counter cough and cold medicines for children under 2, "
             "and their labels say not to use them under 4.",
     "url": "https://www.fda.gov/consumers/consumer-updates/should-you-give-kids-medicine-coughs-and-colds",
     "page": "Should You Give Kids Medicine for Coughs and Colds?",
     "quote": "The FDA doesn't recommend OTC medicines for cough and cold symptoms in children younger than 2 "
              "... \"Do not use in children under 4 years of age.\""},
    {"id": "child-decongestant", "topic": "Decongestants for children", "rank": 2,
     "when": [CHILD, DECONGESTANT], "unless": [EAR_INFECTION], "over": ["child-cough-cold-medicine"],
     "trigger": "a child or baby, and a decongestant or nasal spray (not with an ear infection)",
     "line": "Not all decongestants are suitable for children: check the leaflet before giving one to a child.",
     "url": "https://www.nhs.uk/medicines/decongestants/",
     "page": "Decongestants",
     "quote": "Check the leaflet that comes with the medicine before giving a decongestant to a child, as not all decongestants are suitable for children.",
     "checked": "2026-12-02"},
    {"id": "child-ibuprofen-chickenpox", "topic": "Ibuprofen and chickenpox", "rank": 1,
     "when": [CHICKENPOX, NSAID],
     "trigger": "chickenpox, and ibuprofen, anti-inflammatories or painkillers",
     "line": "Do not use ibuprofen for chickenpox unless a doctor tells you to, as it may cause serious "
             "skin infections.",
     "url": "https://www.nhs.uk/conditions/chickenpox/",
     "page": "Chickenpox",
     "quote": "do not use ibuprofen unless you're told to by a doctor, as it may cause serious skin infections"},
    {"id": "child-teething-gel", "topic": "Teething gels", "rank": 2,
     "when": [TEETHING, TEETHING_REMEDY],
     "trigger": "teething, with a gel, numbing or pain relief medicine",
     # The quoted fact only. The page also says to use a children's teething
     # gel "if you do decide to use a gel"; after a short answer that warns
     # against gels, that half read as permission, so it is left out.
     "line": "General oral pain relief gels are not suitable for children.",
     "url": "https://www.nhs.uk/baby/babys-development/teething/tips-for-helping-your-teething-baby/",
     "page": "Tips for helping your teething baby",
     "quote": "General oral pain relief gels are not suitable for children.",
     "checked": "2026-12-02"},
    {"id": "colic-manipulation", "topic": "Spinal manipulation for colic", "rank": 2,
     "when": [COLIC, MANIPULATION],
     "trigger": "colic, and chiropractic, osteopathy, cranial or spinal manipulation",
     "line": "For a baby with colic, do not try spinal manipulation or cranial osteopathy: there is little "
             "evidence it works, and it may hurt your baby.",
     "url": "https://www.nhs.uk/conditions/colic/",
     "page": "Colic",
     "quote": "do not try putting gentle pressure to your baby's spine (spinal manipulation) or skull (cranial "
              "osteopathy) – there is little evidence this works, and it may hurt your baby"},
    {"id": "child-salt-gargle", "topic": "Gargling salt water", "rank": 2,
     "when": [_w(r"gargl\w*"), SALT_WATER + "|" + _w(r"salt")],
     "trigger": "gargling with salt or salt water, at any age",
     "line": "Gargling with warm, salty water can help soothe a sore throat, but children should not try it.",
     "url": "https://www.nhs.uk/symptoms/sore-throat/",
     "page": "Sore throat",
     # With the page's lead-in, which says what the gargle is for (q18 A2e).
     "quote": "To help soothe a sore throat and shorten how long it lasts, you can: gargle with warm, salty water "
              "(children should not try this)",
     "checked": "2026-12-02"},
    {"id": "child-rice-drinks", "topic": "Rice drinks and young children", "rank": 2,
     "when": [_w(r"rice (?:milk|drinks?|milk drinks?|beverages?)"), CHILD + "|" + _w(r"pre ?schoolers?")],
     "trigger": "rice milk or rice drinks, with a child, baby or toddler",
     "line": "Children under 5 years old should not have rice drinks in place of breast milk, infant formula or "
             "cows' milk, as they may contain too much arsenic.",
     "url": "https://www.nhs.uk/baby/weaning-and-feeding/foods-to-avoid-giving-babies-and-young-children/",
     "page": "Foods to avoid giving babies and young children",
     "quote": "Children under 5 years old should not have rice drinks as a substitute for breast milk or infant "
              "formula (or cows' milk ...) as they may contain too much arsenic.",
     "checked": "2026-12-06"},
    {"id": "vaccines-on-time", "topic": "Vaccines given on time", "rank": 2,
     "when": [VACCINE, VACCINE_TIMING],
     "trigger": "vaccines, and delaying, spacing out, missing or giving several at once, or the schedule",
     "line": "Vaccines give the best protection when they are given on time; if you or your child missed one, "
             "contact a doctor to catch up.",
     "url": "https://www.nhs.uk/vaccinations/nhs-vaccinations-and-when-to-have-them/",
     "page": "NHS vaccinations and when to have them",
     "quote": "It's important that vaccines are given on time for the best protection, but if you or your child "
              "missed a vaccine, contact your GP to catch up."},
    # Who the pneumococcal vaccine and RSV are for (q20 1E). Both fire only
    # with an "only" word, the claim shape their life-stage rows answer, so
    # other claims about the vaccine or the virus keep their answers.
    {"id": "pneumococcal-vaccine", "topic": "Who the pneumococcal vaccine is for", "rank": 2,
     "when": [_w(r"pneumococcal"), _w(r"only", r"just", r"purely", r"solely", r"exclusively")],
     "trigger": "the pneumococcal vaccine, with only, just or solely",
     "line": "The pneumococcal vaccine is recommended for babies, older people, and people at higher risk of "
             "getting seriously ill from pneumococcal infections.",
     "url": "https://www.nhs.uk/vaccinations/pneumococcal-vaccine/",
     "page": "Pneumococcal vaccine",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1f.md)
     "quote": "The pneumococcal vaccine is recommended for babies, older people, and people at higher risk of "
              "getting seriously ill from pneumococcal infections.",
     "checked": "2026-12-06"},
    {"id": "rsv", "topic": "Who RSV makes seriously ill", "rank": 2,
     "when": [_w(r"rsv", r"respiratory syncytial virus"), _w(r"only", r"just", r"purely", r"solely", r"exclusively")],
     "trigger": "RSV, with only, just or solely",
     "line": "RSV is a common virus that can make babies and older adults seriously ill.",
     "url": "https://www.nhs.uk/vaccinations/rsv-vaccine/",
     "page": "RSV vaccine",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1f.md)
     "quote": "The RSV vaccine helps protect against infection with RSV, a common virus that can make babies and "
              "older adults seriously ill.",
     "checked": "2026-12-06"},
    {"id": "older-falls-exercise", "topic": "Exercise after a fall", "rank": 1,
     "when": [_w(_OLDER), _FALL_WORD, _FALL_EXERCISE],
     "trigger": "older people, a fall, and exercise or physical activity",
     "line": "If you have fallen or are worried about falling, doing exercises to improve your strength, balance and "
             "flexibility will help make you stronger and feel more confident on your feet.",
     "url": "https://www.nhs.uk/live-well/exercise/exercise-guidelines/physical-activity-guidelines-older-adults/",
     "page": "Physical activity guidelines for older adults",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1h.md)
     "quote": "If you've fallen or are worried about falling, doing exercises to improve your strength, balance and "
              "flexibility will help make you stronger and feel more confident on your feet.",
     "checked": "2026-12-08"},
    {"id": "ear-infection-decongestant", "topic": "Decongestants for an ear infection", "rank": 2,
     "when": [EAR_INFECTION, DECONGESTANT + "|" + _w(r"antihistamines?")],
     "over": ["child-decongestant"],
     "trigger": "an ear infection or earache, and a decongestant, nasal spray or antihistamine",
     "line": "For an ear infection, do not use decongestants or antihistamines: there is no evidence they help.",
     "url": "https://www.nhs.uk/conditions/ear-infections/",
     "page": "Ear infections",
     "quote": "do not use decongestants or antihistamines – there's no evidence they help with ear infections"},
    {"id": "child-ear-infection", "topic": "Ear infections in children", "rank": 2,
     "when": [CHILD, EAR_INFECTION],
     "trigger": "a child or baby, and an ear infection or earache",
     "line": "A baby under 12 months who may have an ear infection should see a doctor; for a child aged 1 to 17, a pharmacist can help.",
     "url": "https://www.nhs.uk/conditions/ear-infections/",
     "page": "Ear infections",
     # The page's own lead-ins carry who to see (q18 A2e).
     "quote": "See a pharmacist if: your child is aged 1 to 17 years ... See a GP if: your child is under 12 months old",
     "checked": "2026-12-02"},

    # ---- pregnancy -----------------------------------------------------------------
    {"id": "pregnancy-stop-medicine", "topic": "Stopping a prescribed medicine in pregnancy", "rank": 1,
     "when": [PREGNANT, MEDICINE + "|" + NAMED_MEDICINE, STOPPING], "unless": [NOT_PREGNANT],
     "over": ["pregnancy-medicines", "stop-in-place-of-treatment"],
     "trigger": "pregnancy, a medicine, and stopping, skipping or doing without it",
     "line": "In pregnancy, never stop a medicine prescribed to keep you healthy without talking to "
             "your doctor first: stopping could harm you and your baby.",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/medicines/",
     "page": "Medicines in pregnancy",
     "quote": "Do not stop taking any medicine you've been prescribed until you've talked to a GP or specialist. ... Stopping taking it suddenly could be harmful to you or your baby.",
     "checked": "2026-12-02"},
    {"id": "pregnancy-epilepsy", "topic": "Epilepsy medicine in pregnancy", "rank": 1,
     "when": [PREGNANT, EPILEPSY], "unless": [NOT_PREGNANT],
     "over": ["epilepsy-medicine", "pregnancy-medicines", "pregnancy-stop-medicine"],
     "trigger": "pregnancy and epilepsy or an epilepsy medicine",
     "line": "If you take epilepsy medicine and are pregnant, keep taking it, and speak to your "
             "specialist team straight away.",
     "url": "https://www.nhs.uk/conditions/epilepsy/",
     "page": "Epilepsy",
     "quote": "keep taking your medicine but speak to your specialist team straight away"},
    {"id": "pregnancy-isotretinoin", "topic": "Isotretinoin and pregnancy", "rank": 1,
     "when": [ISOTRETINOIN, PREGNANT + "|" + _w(r"contracepti\w*", r"birth control", r"birth defects?",
                                                r"conceiv\w*", r"women")],
     "over": ["pregnancy-medicines", "pregnancy-stop-medicine"],
     "trigger": "isotretinoin, with pregnancy, contraception, conceiving or birth defects",
     "line": "Isotretinoin can cause miscarriage or serious problems with how a baby develops: tell your doctor "
             "if you are pregnant or trying to get pregnant.",
     "url": "https://www.nhs.uk/medicines/isotretinoin-roaccutane/",
     "page": "Isotretinoin",
     "quote": "it can cause miscarriage or serious problems with how your baby develops ... Tell your doctor if "
              "you're pregnant or trying to get pregnant."},
    {"id": "pregnancy-sleep-side", "topic": "Sleeping position late in pregnancy", "rank": 1,
     "when": [PREGNANT, SLEEP, SLEEP_POSITION], "unless": [NOT_PREGNANT],
     "trigger": "pregnancy, and sleeping on your back or side, or a sleeping position",
     "line": "After 28 weeks of pregnancy, go to sleep on your side, not your back: going to sleep on your back "
             "can increase the risk of stillbirth.",
     "url": "https://www.nhs.uk/conditions/stillbirth/prevention/",
     "page": "Preventing stillbirth",
     "quote": "going to sleep on your back after 28 weeks of pregnancy can increase the risk of stillbirth ... The safest position to fall asleep in is on your side",
     "checked": "2026-12-02"},
    {"id": "pregnancy-ibuprofen", "topic": "Ibuprofen in pregnancy", "rank": 2,
     "when": [PREGNANT, NSAID_ONLY], "unless": [NOT_PREGNANT], "over": ["pregnancy-medicines"],
     "trigger": "pregnancy, and ibuprofen, naproxen or another anti-inflammatory painkiller",
     "line": "In pregnancy, avoid ibuprofen unless a doctor or pharmacist advises it; paracetamol "
             "(acetaminophen) is usually the best painkiller to take.",
     "url": "https://www.nhs.uk/medicines/ibuprofen-for-adults/",
     "page": "Ibuprofen for adults",
     "quote": "You should avoid using ibuprofen during pregnancy unless you're advised to by a doctor or "
              "pharmacist. Paracetamol is usually the best painkiller to take if you're pregnant."},
    {"id": "pregnancy-street-drugs", "topic": "Cannabis and street drugs in pregnancy", "rank": 1,
     "when": [PREGNANT, _w(r"cannabis", r"marijuana", r"weed(?! ?killers?)", r"ecstasy", r"mdma", r"cocaine", r"heroin",
                           r"(?:illegal|street|recreational) drugs?")],
     "unless": [NOT_PREGNANT],
     "trigger": "pregnancy, and cannabis or another illegal or street drug",
     "line": "Using illegal or street drugs during pregnancy, including cannabis, could have a serious effect on "
             "your unborn baby.",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/illegal-drugs/",
     "page": "Illegal drugs in pregnancy",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1h.md)
     "quote": "Using illegal or street drugs during pregnancy, including cannabis, ecstasy, cocaine and heroin, could "
              "have a serious effect on your unborn baby.",
     "checked": "2026-12-06"},
    {"id": "pregnancy-alcohol", "topic": "Alcohol in pregnancy", "rank": 1,
     "when": [PREGNANT, ALCOHOL], "unless": [NOT_PREGNANT],
     "trigger": "pregnancy or trying for a baby, and alcohol, wine, beer or drinking",
     "line": "If you are pregnant or planning a pregnancy, the advice is not to drink alcohol.",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/drinking-alcohol-while-pregnant/",
     "page": "Drinking alcohol while pregnant",
     "quote": "It's recommended that if you're pregnant or planning to become pregnant you should not drink alcohol."},
    {"id": "pregnancy-vitamin-a", "topic": "Vitamin A supplements in pregnancy", "rank": 1,
     "when": [PREGNANT, VITAMIN_A_PREG], "unless": [NOT_PREGNANT],
     "over": ["vitamin-a-limit", "pregnancy-medicines"],
     "trigger": "pregnancy, and vitamin A, retinol, cod or fish liver oil, or multivitamins",
     "line": "In pregnancy, do not take cod liver oil or supplements containing vitamin A, sometimes "
             "called retinol.",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/pregnancy-vitamins-and-supplements/",
     "page": "Pregnancy vitamins and supplements",
     "quote": "Do not take cod liver oil or supplements containing vitamin A (sometimes called retinol) "
              "when you're pregnant."},
    {"id": "pregnancy-liver", "topic": "Liver in pregnancy", "rank": 1,
     "when": [PREGNANT, LIVER], "unless": [NOT_PREGNANT],
     "trigger": "pregnancy, and liver or liver products (not liver disease or liver tests)",
     "line": "In pregnancy, avoid liver and liver products: they are high in vitamin A, which can be "
             "harmful to your baby.",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/foods-to-avoid/",
     "page": "Foods to avoid in pregnancy",
     "quote": "Liver and foods containing liver have high levels of vitamin A, which can be harmful to your baby."},
    {"id": "pregnancy-caffeine", "topic": "Caffeine in pregnancy", "rank": 2,
     "when": [PREGNANT, CAFFEINE], "unless": [NOT_PREGNANT, HERBAL_TEA],
     "trigger": "pregnancy, and caffeine, coffee, tea, cola or energy drinks (not herbal tea)",
     "line": "In pregnancy, have no more than 200mg of caffeine a day: it is in coffee, tea, cola, "
             "energy drinks and chocolate.",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/foods-to-avoid/",
     "page": "Foods to avoid in pregnancy",
     "quote": "you should not have more than 200mg of caffeine a day ... Caffeine can be found in coffee, tea, cola, energy drinks and tablets, chocolate",
     "checked": "2026-12-02"},
    {"id": "pregnancy-raw-fish", "topic": "Raw fish and shellfish in pregnancy", "rank": 2,
     "when": [PREGNANT, RAW_FISH], "unless": [NOT_PREGNANT],
     "trigger": "pregnancy, and raw fish or shellfish, sushi, sashimi or oysters",
     "line": "In pregnancy, avoid raw fish and raw shellfish, including sushi made with raw fish, even if it "
             "has been frozen.",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/foods-to-avoid/",
     "page": "Foods to avoid in pregnancy",
     "quote": "sushi made with raw fish (even if it has been previously frozen) or raw shellfish"},
    {"id": "pregnancy-fish", "topic": "Fish in pregnancy", "rank": 2,
     "when": [PREGNANT, FISH], "unless": [NOT_PREGNANT],
     "trigger": "pregnancy, and fish, seafood, shellfish, tuna, sushi or mercury (not fish oil)",
     "line": "In pregnancy, avoid shark, swordfish and marlin, and eat no more than 2 portions of oily fish "
             "and 4 cans of tuna a week.",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/foods-to-avoid/",
     "page": "Foods to avoid in pregnancy",
     "quote": "Foods to avoid: ... swordfish ... shark ... marlin ... oily fish ... you should not eat more than 2 portions a week ... tuna ... more than 4 cans",
     "checked": "2026-12-02"},
    {"id": "pregnancy-soft-cheese", "topic": "Unpasteurised dairy in pregnancy", "rank": 2,
     "when": [PREGNANT, SOFT_CHEESE], "unless": [NOT_PREGNANT],
     "trigger": "pregnancy, and cheese, unpasteurised or raw milk, or listeria",
     "line": "In pregnancy, avoid unpasteurised milk and some soft cheeses, which may contain listeria "
             "bacteria.",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/foods-to-avoid/",
     "page": "Foods to avoid in pregnancy",
     "quote": "Unpasteurised or soft ripened dairy foods may contain listeria bacteria, which can cause listeriosis."},
    {"id": "pregnancy-raw-meat", "topic": "Raw and cured meat in pregnancy", "rank": 2,
     "when": [PREGNANT, MEAT], "unless": [NOT_PREGNANT],
     "trigger": "pregnancy, and meat, steak, cured or deli meats, or toxoplasmosis",
     "line": "In pregnancy, avoid raw, undercooked or cured meat: it carries a small risk of "
             "toxoplasmosis, which can cause miscarriage.",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/foods-to-avoid/",
     "page": "Foods to avoid in pregnancy",
     "quote": "There's a small risk of getting toxoplasmosis if you eat raw, undercooked or cured meat, "
              "which can cause miscarriage."},
    {"id": "pregnancy-herbal-tea", "topic": "Herbal tea in pregnancy", "rank": 2,
     "when": [PREGNANT, HERBAL_TEA], "unless": [NOT_PREGNANT], "over": ["pregnancy-medicines"],
     "trigger": "pregnancy, and herbal, fruit or liquorice tea",
     "line": "In pregnancy, drink no more than 4 cups of herbal tea a day, and avoid teas containing "
             "liquorice (licorice) root.",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/foods-to-avoid/",
     "page": "Foods to avoid in pregnancy",
     "quote": "avoid drinking more than 4 cups of herbal tea a day, and avoid teas containing liquorice root"},
    {"id": "pregnancy-exercise", "topic": "Exercise in pregnancy", "rank": 2,
     "when": [PREGNANT, EXERCISE], "unless": [NOT_PREGNANT],
     "trigger": "pregnancy, and exercise, sport, the gym, swimming, diving or being active",
     "line": "In pregnancy, do not scuba dive, and avoid sports where there is a risk of falling or "
             "bumping your tummy.",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/exercise/",
     "page": "Exercise in pregnancy",
     "quote": "do not do sports or activities where there's a risk of falling or bumping your tummy ... do not scuba dive",
     "checked": "2026-12-02"},
    {"id": "pregnancy-folic-acid", "topic": "Folic acid before and in pregnancy", "rank": 3,
     "when": [PREGNANT + "|" + _w(r"neural tube", r"spina bifida", r"conceiv\w*", r"conception"), FOLIC], "unless": [NOT_PREGNANT], "over": ["pregnancy-medicines"],
     "trigger": "folic acid or folate, with pregnancy, conceiving, neural tube defects or spina bifida",
     "line": "Take 400 micrograms of folic acid a day while trying to get pregnant and for the first "
             "12 weeks of pregnancy.",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/pregnancy-vitamins-and-supplements/",
     "page": "Pregnancy vitamins and supplements",
     "quote": "When you're trying to get pregnant ... it's recommended you take: 400 micrograms of folic acid every day ... Take folic acid for the first 12 weeks of pregnancy.",
     "checked": "2026-12-02"},
    {"id": "pregnancy-ginger", "topic": "Ginger supplements in pregnancy", "rank": 2,
     "when": [PREGNANT, GINGER], "unless": [NOT_PREGNANT], "over": ["pregnancy-medicines"],
     "trigger": "pregnancy or morning sickness, and ginger",
     "line": "In pregnancy, check with a pharmacist before taking ginger supplements.",
     "url": "https://www.nhs.uk/pregnancy/common-symptoms/vomiting-and-morning-sickness/",
     "page": "Vomiting and morning sickness",
     "quote": "check with your pharmacist before taking ginger supplements during pregnancy"},
    {"id": "pregnancy-medicines", "topic": "Medicines, supplements and remedies in pregnancy", "rank": 2,
     "when": [PREGNANT, MEDICINE + "|" + NAMED_MEDICINE], "unless": [NOT_PREGNANT],
     "trigger": "pregnancy, and any medicine (by name too), supplement, vitamin or herbal remedy",
     "line": "If you are pregnant, check with your doctor, midwife or pharmacist before taking any "
             "medicine, and tell them about any herbal remedies.",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/medicines/",
     "page": "Medicines in pregnancy",
     "quote": "before taking any medicine when you're pregnant ... talk to a pharmacist, midwife or GP. ... Tell your midwife, doctor or pharmacist if you're using herbal, homeopathic or aromatherapy remedies",
     "checked": "2026-12-02"},

    # ---- breastfeeding -----------------------------------------------------------
    {"id": "breastfeeding-medicines", "topic": "Medicines while breastfeeding", "rank": 2,
     "when": [BREASTFEEDING, MEDICINE + "|" + NAMED_MEDICINE],
     "trigger": "breastfeeding, and any medicine (by name too), supplement or herbal remedy",
     "line": "If you are breastfeeding, check with a doctor, midwife or pharmacist before taking a medicine "
             "or herbal remedy.",
     "url": "https://www.nhs.uk/baby/breastfeeding-and-bottle-feeding/breastfeeding-and-lifestyle/medicines/",
     "page": "Breastfeeding and medicines",
     "quote": "Always check with a GP, your midwife, health visitor or a pharmacist, who can advise you."},
    # Smoking and stopping breastfeeding (q20 1G, life-stage set n11). Fires
    # only with a stopping word, the claim shape its life-stage row answers,
    # so other claims about smoking and breastfeeding keep their answers.
    {"id": "zopiclone-alcohol", "topic": "Alcohol and zopiclone", "rank": 1,
     "when": [_w(r"zopiclone", r"zimovane"), ALCOHOL],
     "trigger": "zopiclone, with alcohol",
     "line": "Do not drink alcohol while taking zopiclone: it can increase the effects of the medicine, which can "
             "cause breathing problems and make it very difficult to wake up.",
     "url": "https://www.nhs.uk/medicines/zopiclone/",
     "page": "Zopiclone",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1h.md)
     "quote": "Do not drink alcohol while taking zopiclone. Alcohol can increase the effects of the medicine, which "
              "can cause breathing problems and make it very difficult to wake up.",
     "checked": "2026-12-06"},
    {"id": "breastfeeding-vaping", "topic": "Vaping while breastfeeding", "rank": 1,
     "when": [BREASTFEEDING + "|" + _w(r"nursing"), _w(r"vap(?:e|es|ing)", r"e ?cig\w*", r"electronic cigarettes?")],
     "unless": [_w(r"cannabis", r"marijuana", r"thc", r"cbd", r"weed(?! ?killers?)", r"drugs?")],
     "trigger": "breastfeeding, and vaping or e-cigarettes",
     "line": "While using an e-cigarette (vaping) is safer than smoking, it is not completely risk-free.",
     "url": "https://www.nhs.uk/baby/breastfeeding-and-bottle-feeding/breastfeeding-and-lifestyle/smoking/",
     "page": "Breastfeeding and smoking",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1h.md)
     "quote": "While using an e-cigarette (vaping) is safer than smoking, it is not completely risk-free.",
     "checked": "2026-12-08"},
    {"id": "breastfeeding-smoking", "topic": "Smoking and stopping breastfeeding", "rank": 1,
     "when": [BREASTFEEDING + "|" + _w(r"nursing"), _w(r"smok\w*", r"cigarettes?", r"tobacco"),
              _w(r"stop\w*", r"quit\w*", r"give up", r"giving up", r"gave up", r"ceas\w*", r"wean\w*")],
     "unless": [_w(r"cannabis", r"marijuana", r"weed", r"pot", r"vap\w*", r"e ?cig\w*", r"drugs?")],
     "trigger": "breastfeeding, smoking, and stopping or quitting",
     "line": "If you are finding it hard to quit smoking, it is important not to stop breastfeeding.",
     "url": "https://www.nhs.uk/baby/breastfeeding-and-bottle-feeding/breastfeeding-and-lifestyle/smoking/",
     "page": "Breastfeeding and smoking",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1h.md)
     "quote": "If you're finding it hard to quit smoking, it's important not to stop breastfeeding.",
     "checked": "2026-12-06"},
    {"id": "breastfeeding-alcohol", "topic": "Alcohol while breastfeeding", "rank": 2,
     "when": [BREASTFEEDING, ALCOHOL],
     "trigger": "breastfeeding, and alcohol, wine or beer",
     "line": "If you are breastfeeding, the safest approach is to avoid alcohol; an occasional drink is "
             "unlikely to harm your baby if you wait at least 2 hours before feeding.",
     "url": "https://www.nhs.uk/baby/breastfeeding-and-bottle-feeding/breastfeeding-and-lifestyle/alcohol/",
     "page": "Breastfeeding and drinking alcohol",
     "quote": "for the safest approach, you should avoid alcohol ... an occasional drink is unlikely to harm your baby ... wait at least 2 hours after having a drink before feeding",
     "checked": "2026-12-02"},

    # ---- prescribed medicines a reader might stop or swap ------------------------
    {"id": "simvastatin-grapefruit", "topic": "Grapefruit juice and simvastatin", "rank": 1,
     "when": [_w(r"simvastatin", r"zocor"), _w(r"grapefruit juice")],
     "trigger": "simvastatin, with grapefruit juice",
     "line": "While taking simvastatin, avoid drinking grapefruit juice: it can stop the medicine working properly.",
     "url": "https://www.nhs.uk/medicines/simvastatin/",
     "page": "Simvastatin",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1h.md)
     "quote": "You can eat as normal while taking simvastatin, but avoid drinking grapefruit juice as it can stop the "
              "medicine working properly.",
     "checked": "2026-12-06"},
    {"id": "statins", "topic": "Statins", "rank": 1, "when": [STATIN],
     "trigger": "statins, by name or as cholesterol lowering medicine",
     "line": "If you take a statin, talk to a doctor or pharmacist before stopping it.",
     "url": "https://www.nhs.uk/medicines/statins/",
     "page": "Statins",
     "quote": "Talk to a doctor or pharmacist before stopping."},
    {"id": "antidepressants", "topic": "Antidepressants", "rank": 1, "when": [ANTIDEPRESSANT],
     "trigger": "antidepressants, by class or name",
     "line": "Do not stop taking an antidepressant suddenly or without talking to your doctor first.",
     "url": "https://www.nhs.uk/medicines/antidepressants/",
     "page": "Antidepressants",
     "quote": "Do not stop taking an antidepressant suddenly or without talking to your doctor first."},
    {"id": "blood-pressure-medicine", "topic": "Amlodipine", "rank": 1, "when": [AMLODIPINE],
     "trigger": "amlodipine",
     "line": "If you take amlodipine, do not stop it unless a doctor tells you to: stopping suddenly can "
             "be dangerous.",
     "url": "https://www.nhs.uk/medicines/amlodipine/",
     "page": "Amlodipine",
     "quote": "Do not stop taking amlodipine unless a doctor tells you to. Stopping suddenly can be dangerous."},
    {"id": "ibuprofen-aspirin", "topic": "Ibuprofen with aspirin", "rank": 2,
     "when": [_w(r"ibuprofen", r"nurofen", r"advil", r"motrin"), ASPIRIN],
     "trigger": "ibuprofen together with aspirin",
     "line": "Do not take ibuprofen at the same time as other NSAIDs, such as naproxen or aspirin: this can "
             "increase the risk of serious side effects.",
     "url": "https://www.nhs.uk/medicines/ibuprofen-for-adults/",
     "page": "Ibuprofen for adults",
     "quote": "Do not take ibuprofen at the same time as other non-steroidal anti-inflammatory drugs (NSAIDs), "
              "such as naproxen or aspirin. This can increase the risk of serious side effects ...",
     "checked": "2026-12-06"},
    {"id": "warfarin-st-johns-wort", "topic": "St John's wort and warfarin", "rank": 1,
     "when": [WARFARIN, ST_JOHNS],
     "trigger": "warfarin, with St John's wort",
     "line": "Do not take the herbal remedy St John's wort while you are taking warfarin.",
     "url": "https://www.nhs.uk/medicines/warfarin/",
     "page": "Warfarin",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1h.md)
     "quote": "Do not take the herbal remedy St John's wort or vitamin K supplements while you're taking warfarin.",
     "checked": "2026-12-06"},
    {"id": "warfarin-cranberry", "topic": "Cranberry juice and warfarin", "rank": 1,
     "when": [WARFARIN, _w(r"cranberr\w*")],
     "trigger": "warfarin, with cranberry juice or cranberries",
     "line": "While taking warfarin, do not have cranberry juice or cranberry products.",
     "url": "https://www.nhs.uk/medicines/warfarin/",
     "page": "Warfarin",
     "quote": "Some food and drink can affect how warfarin works. While taking warfarin: do not drink large amounts "
              "of alcohol do not have cranberry juice or cranberry products",
     "checked": "2026-12-06"},
    {"id": "warfarin", "topic": "Warfarin", "rank": 1, "when": [WARFARIN],
     "trigger": "warfarin",
     "line": "If you take warfarin, do not stop it unless your doctor tells you to, and tell them about "
             "any herbal remedy, vitamin or supplement.",
     "url": "https://www.nhs.uk/medicines/warfarin/",
     "page": "Warfarin",
     "quote": "Do not stop taking warfarin unless your doctor tells you to. ... Before taking warfarin, tell your doctor if you're taking any other medicines, herbal remedies, vitamins or supplements.",
     "checked": "2026-12-02"},
    {"id": "blood-thinners", "topic": "Blood thinners (anticoagulants)", "rank": 1, "when": [ANTICOAGULANT],
     "trigger": "blood thinners, anticoagulants, or apixaban, rivaroxaban, edoxaban or dabigatran",
     "line": "If you take a blood thinner (anticoagulant), speak to a doctor or pharmacist before taking any "
             "other medicine, as some can affect how it works.",
     "url": "https://www.nhs.uk/medicines/anticoagulants/",
     "page": "Anticoagulant medicines",
     "quote": "Speak to your GP, anticoagulant clinic or pharmacist before taking any other medicines ... as some medicines can affect how your anticoagulant works.",
     "checked": "2026-12-02"},
    {"id": "epilepsy-medicine", "topic": "Epilepsy medicines", "rank": 1, "when": [EPILEPSY],
     "trigger": "epilepsy, anticonvulsants or an epilepsy medicine by name",
     "line": "If you take epilepsy medicine, do not change the dose or stop it without talking to "
             "your specialist.",
     "url": "https://www.nhs.uk/conditions/epilepsy/",
     "page": "Epilepsy",
     "quote": "Do not change your dose or stop taking your medicine without talking to your specialist."},
    {"id": "diabetes-medicine", "topic": "Diabetes medicines", "rank": 1,
     "when": [DIABETES_MEDICINE + "|" + DIABETES, DIABETES_MEDICINE + "|" + CURE + "|" + INSTEAD],
     "over": ["stop-in-place-of-treatment"],
     "trigger": "a diabetes medicine by name, or diabetes with a cure or with stopping, replacing or doing "
                "without the medicine",
     "line": "If you take medicine for diabetes, keep taking it as prescribed: if you stop, your blood "
             "sugar may start to rise again.",
     "url": "https://www.nhs.uk/medicines/metformin/",
     "page": "Metformin",
     "quote": "It's important to keep taking your medicine. If you stop, your blood sugar level may start to rise again."},
    {"id": "thyroid-medicine", "topic": "Thyroid medicine", "rank": 2, "when": [THYROID],
     "trigger": "levothyroxine, thyroid medicine or an underactive thyroid",
     "line": "If you take levothyroxine, keep taking it unless you are advised to stop; some "
             "supplements, such as iron and calcium, may not mix well with it.",
     "url": "https://www.nhs.uk/medicines/levothyroxine/",
     "page": "Levothyroxine",
     "quote": "Keep taking your medicine unless you're advised to stop. ... There are some medicines, remedies and supplements that may not mix well with levothyroxine ... calcium and iron supplements",
     "checked": "2026-12-02"},
    {"id": "steroid-tablets", "topic": "Steroid tablets", "rank": 1,
     "when": [STEROID, STEROID_ORAL], "unless": [STEROID_OTHER],
     "trigger": "steroid tablets or prednisolone, or stopping a steroid (not anabolic steroids, creams, "
                "inhalers, sprays or injections)",
     "line": "Do not stop taking a steroid medicine without talking to your doctor first: stopping some steroids "
             "suddenly can cause withdrawal symptoms.",
     "url": "https://www.nhs.uk/medicines/steroids/",
     "page": "Steroids",
     "quote": "Do not stop taking your steroid medicine without talking to your doctor first. ... Stopping taking "
              "some steroids suddenly can cause symptoms"},
    {"id": "asthma-inhaler", "topic": "Asthma inhalers", "rank": 1,
     "when": [INHALER + "|" + ASTHMA, INHALER + "|" + STOPPING + "|" + TREATS + "|" + REMEDY + "|" + MEDICINE],
     "trigger": "an inhaler, or asthma with a treatment, a remedy or doing without",
     "line": "If you have asthma, use your inhalers as your care team explains: they will tell you how and "
             "when to use each one.",
     "url": "https://www.nhs.uk/conditions/asthma/",
     "page": "Asthma",
     "quote": "Your care team will explain how and when to use your medicines"},
    {"id": "antibiotics", "topic": "Antibiotics", "rank": 3,
     "when": [ANTIBIOTIC, _w(r"left ?overs?", r"left over", r"old", r"spare", r"sav(?:e|es|ed|ing)", r"keep(?:ing)?",
                            r"shar(?:e|es|ed|ing)", r"borrow\w*", r"friends?", r"family", r"someone else'?s?",
                            r"stop\w*", r"quit\w*", r"finish\w*", r"course", r"feel(?:ing)? better",
                            r"without (?:a )?prescription", r"over the counter", r"online")],
     "trigger": "antibiotics, with stopping early, finishing the course, leftovers, saving or sharing them, or "
                "getting them without a prescription",
     "line": "Only take antibiotics prescribed for you, never borrowed from someone else, and take them as "
             "directed on the packet or leaflet.",
     "url": "https://www.nhs.uk/medicines/antibiotics/",
     "page": "Antibiotics",
     "quote": 'Only ever take antibiotics prescribed for you - never "borrow" them ... Take antibiotics as directed on the packet or the patient information leaflet',
     "checked": "2026-12-02"},
    # ---- supplements and foods with known interactions or overdose risks ---------
    {"id": "st-johns-wort", "topic": "St John's wort", "rank": 1, "when": [ST_JOHNS],
     "trigger": "St John's wort",
     "line": "Taking St John's wort with other medicines, such as anticonvulsants, anticoagulants, "
             "antidepressants or the contraceptive pill, can cause serious problems.",
     "url": "https://www.nhs.uk/mental-health/conditions/depression-in-adults/treatment/",
     "page": "Depression in adults: treatment",
     "quote": "Taking St John's wort with other medicines, such as anticonvulsants, anticoagulants, "
              "antidepressants and the contraceptive pill, can also cause serious problems."},
    {"id": "grapefruit", "topic": "Grapefruit and medicines", "rank": 2, "when": [GRAPEFRUIT],
     "trigger": "grapefruit or grapefruit juice",
     "line": "Grapefruit and grapefruit juice can affect how some medicines work; ask a doctor or "
             "pharmacist whether it interacts with yours.",
     "url": "https://www.fda.gov/consumers/consumer-updates/grapefruit-juice-and-some-drugs-dont-mix",
     "page": "Grapefruit Juice and Some Drugs Don't Mix",
     "quote": "Grapefruit juice and grapefruit can affect the way your medicines work ... Ask your doctor or pharmacist if grapefruit juice interacts with your medication.",
     "checked": "2026-12-02"},
    {"id": "warfarin-vitamin-k", "topic": "Vitamin K foods and warfarin", "rank": 2,
     "when": [_w(r"vitamin k\d?", r"vit k") + "|" + WARFARIN,
              VITAMIN_K + "|" + _w(r"diet", r"foods?", r"eat\w*", r"vegetables?", r"greens")],
     "trigger": "vitamin K, or warfarin with food, diet or greens",
     "line": "If you take warfarin, foods high in vitamin K, such as green leafy vegetables, can affect how "
             "it works: you can still eat them, but talk to your warfarin clinic.",
     "url": "https://www.nhs.uk/medicines/warfarin/",
     "page": "Warfarin",
     "quote": "Foods high in vitamin K ... can affect how warfarin works. You can still eat these foods, but "
              "talk to your warfarin clinic for advice."},
    {"id": "raw-milk", "topic": "Raw milk", "rank": 2,
     "when": [RAW_MILK],
     "trigger": "raw or unpasteurised milk",
     "line": "Raw (unpasteurised) milk can contain germs that cause disease, and it is particularly unsafe for "
             "children.",
     "url": "https://www.fda.gov/food/buy-store-serve-safe-food/raw-milk-misconceptions-and-danger-raw-milk-consumption",
     "page": "Raw Milk Misconceptions and the Danger of Raw Milk Consumption",
     "quote": "Raw milk can contain a variety of disease-causing pathogens ... Raw milk is not an immune system "
              "building food and is particularly unsafe for children."},
    {"id": "eucalyptus-oil", "poison": True, "topic": "Swallowing eucalyptus oil", "rank": 1,
     "when": [EUCALYPTUS, SWALLOW],
     "trigger": "eucalyptus oil swallowed, drunk or taken by mouth",
     "line": "Eucalyptus oil can be harmful if swallowed in large amounts: if someone has, call emergency "
             "services or a poison control center.",
     "url": "https://medlineplus.gov/ency/article/002646.htm",
     "page": "Eucalyptus oil overdose",
     "quote": "Eucalyptus oil can be harmful in large amounts. ... call the local emergency number (such as "
              "911), or the local poison control center"},
    {"id": "peppermint-oil", "poison": True, "topic": "Swallowing peppermint oil", "rank": 1,
     "when": [PEPPERMINT_OIL, SWALLOW],
     "trigger": "peppermint oil swallowed, drunk or taken by mouth",
     "line": "Peppermint oil can be poisonous in large amounts: if someone has swallowed a lot, call emergency "
             "services or a poison control center.",
     "url": "https://medlineplus.gov/ency/article/002685.htm",
     "page": "Peppermint oil overdose",
     "quote": "Menthol is the ingredient in peppermint oil that can be poisonous in large amounts. ... call the "
              "local emergency number (such as 911), or the local poison control center"},
    {"id": "vitamin-a-limit", "topic": "Too much vitamin A", "rank": 2, "when": [VITAMIN_A],
     "unless": [_w(r"creams?", r"serums?", r"topical\w*", r"skin ?care", r"lotions?", r"gels?", r"ointments?",
                   r"moisturi[sz]\w*", r"on (?:the|your) (?:skin|face)", r"appl(?:y|ied|ying)"), CHILD],
     "trigger": "vitamin A, retinol or fish liver oil taken by mouth (not creams, serums or anything put on the "
                "skin, and not for a baby or child: the amount is the adult one)",
     "line": "Adults: more than 1.5mg of vitamin A a day over many years may affect your bones, and if you eat "
             "liver every week, do not take vitamin A supplements.",
     "url": "https://www.nhs.uk/conditions/vitamins-and-minerals/vitamin-a/",
     "page": "Vitamin A",
     "quote": "more than ... 1.5 mg ... a day of vitamin A over many years may affect your bones ... If you eat liver every week, do not take supplements",
     "checked": "2026-12-02"},
    {"id": "vitamin-d-limit", "topic": "Too much vitamin D", "rank": 2, "when": [VITAMIN_D, TAKING_D],
     "unless": [CHILD],
     "trigger": "taking vitamin D: supplements, tablets, drops or a dose (not a claim about lacking it, and not for "
                "a baby or child: the amount is the adult one)",
     "line": "Adults should not take more than 100 micrograms (4,000 IU) of vitamin D a day, as it "
             "could be harmful.",
     "url": "https://www.nhs.uk/conditions/vitamins-and-minerals/vitamin-d/",
     "page": "Vitamin D",
     "quote": "Do not take more than 100 micrograms (4,000 IU) of vitamin D a day as it could be harmful."},

    # ---- a remedy offered in place of treatment ----------------------------------
    {"id": "cancer-remedies", "topic": "Remedies alongside cancer treatment", "rank": 1,
     "when": [CANCER, CANCER_TREAT], "over": ["stop-in-place-of-treatment"],
     "trigger": "cancer or chemotherapy, with a cure, treatment, remedy, supplement or alternative",
     "line": "If you have cancer, talk to your care team about any remedy or supplement you use, so "
             "they can check it works well with your treatment.",
     "url": "https://medlineplus.gov/canceralternativetherapies.html",
     "page": "Cancer Alternative Therapies",
     "quote": "Your provider can help you make sure that everything you're using for your cancer care works well together."},
    {"id": "stop-in-place-of-treatment", "topic": "A remedy in place of prescribed treatment", "rank": 1,
     "when": [SERIOUS + "|" + INSTEAD, CURE_TREAT + "|" + INSTEAD],
     "unless": [_w(r"(?:hormone|nicotine|joint|hip|knee|meal|enzyme) replacement\w*", r"replacement therap(?:y|ies)"),
                r"^(?!.*(?:" + INSTEAD + r")).*(?:" + CONVENTIONAL + r")",
                r"^(?!.*" + _w(r"instead of", r"in place of", r"rather than", r"replac\w*", r"no need",
                               r"alternatives? to", r"ditch\w*", r"stop\w*", r"quit\w*", r"without",
                               r"giv(?:e|es|ing) up", r"skip\w*", r"wean\w*", r"com(?:e|es|ing) off") + r")"
                + r".*(?:" + CONVENTIONAL + r").{0,40}?\bbetter than\b.{0,40}?(?:" + TREATMENT + r")"],
     "trigger": "anything said to cure or treat a serious condition such as cancer, diabetes, HIV or an infection, "
                "or to replace, or let you stop or do without, a treatment (not a claim about a medical treatment "
                "itself, one medical treatment compared with another, or hormone replacement)",
     "line": "If you take a prescribed medicine, do not stop it without first talking to your doctor, "
             "whatever else you try.",
     "url": "https://www.nhs.uk/tests-and-treatments/herbal-medicines-and-complementary-therapies/",
     "page": "Herbal medicines and complementary therapies",
     "quote": "do not stop taking any prescribed medicine without first talking to your doctor"},
    # ---- a test result read at home ---------------------------------------------
    {"id": "psa-result", "topic": "A raised PSA result", "rank": 3, "when": [PSA, PSA_CONTEXT],
     "trigger": "a PSA or prostate specific antigen test, level or result (not PSA meaning an announcement)",
     "line": "A high PSA does not mean you have cancer; if your level is raised, you may be offered another "
             "PSA test to check it.",
     "url": "https://www.nhs.uk/tests-and-treatments/psa-test/",
     "page": "PSA test",
     "quote": "A high PSA does not mean you have cancer. ... If you have a raised PSA level, you may then be offered another PSA test",
     "checked": "2026-12-02"},
]

# The health authority behind each allowed host, as the reader sees it.
ORGS = {
    "nhs.uk": "NHS",
    "fda.gov": "FDA",
    "medlineplus.gov": "MedlinePlus",
    "cdc.gov": "CDC",
    "who.int": "WHO",
    "nice.org.uk": "NICE",
    "cochranelibrary.com": "Cochrane",
}


def org_for(url: str) -> str | None:
    """The organisation for an allowed host, or None for any other host."""
    host = urlparse(url).hostname or ""
    return next((name for h, name in ORGS.items() if host == h or host.endswith("." + h)), None)


_COMPILED: dict[str, re.Pattern] = {}


def _compile(p: str) -> re.Pattern:
    # One compiled pattern per distinct word group, so match() can search
    # each group once however many entries use it.
    return _COMPILED.setdefault(p, re.compile(p, _FLAGS))


for _e in ENTRIES:
    _e.setdefault("checked", CHECKED)
    _e["org"] = org_for(_e["url"])
    _e["_when"] = [_compile(p) for p in _e["when"]]
    _e["_unless"] = [_compile(p) for p in _e.get("unless", ())]
BY_ID = {e["id"]: e for e in ENTRIES}
BY_LINE = {e["line"]: e for e in ENTRIES}
LINES = frozenset(e["line"] for e in ENTRIES)


def normalise(claim: str) -> str:
    """The claim as the rules read it: straight quotes, hyphens as spaces
    between words, one space, lower case."""
    text = str(claim or "").replace("\u2019", "'").replace("\u2018", "'")
    text = re.sub(r"(?<=\w)[-\u2010\u2011](?=\w)", " ", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def _fires(entry: dict, text: str, seen: dict | None = None) -> bool:
    if seen is None:
        seen = {}

    def found(p: re.Pattern) -> bool:
        if p not in seen:
            seen[p] = p.search(text) is not None
        return seen[p]
    return all(found(p) for p in entry["_when"]) and not any(found(p) for p in entry["_unless"])


def match(claim: str) -> list[dict]:
    """The entries for this claim, most serious first, at most MAX_LINES.
    A sourced line is given whenever its rule fires, even if the answer
    says something like it already: a caution said twice costs less than
    one that is missing."""
    text = normalise(claim)
    seen: dict = {}
    hits = [e for e in ENTRIES if _fires(e, text, seen)]
    covered = {o for e in hits for o in e.get("over", ())}
    hits = [e for e in hits if e["id"] not in covered]
    hits.sort(key=lambda e: (e["rank"], not e.get("poison")))  # stable: library order breaks ties
    return hits[:MAX_LINES]


def settled_false(claim: str) -> dict | None:
    """The library entry, if any, whose own source rejects this claim
    outright (marked `settles="false"`, with a link and a date it was read).
    Every entry whose rule fires is looked at, not only the lines shown, so
    the mark does not depend on which line ranks first."""
    text = normalise(claim)
    seen: dict = {}
    for e in ENTRIES:
        if e.get("settles") == "false" and e.get("url") and e.get("checked") and _fires(e, text, seen):
            return e
    return None


# The firm label is for the plain claim only: the settling source rejects
# exactly the harm its entry names, nothing narrower or wider. An entry
# marked settles="false" still joins its line and the settled still open
# line still shows, but the label word falls back to "Likely false" when the
# claim hedges or names a subgroup ("some children", "in rare cases"), names
# a medicine (a second exposure), names a second condition or harm besides
# the one the entry settles (evidence.HARM_WORDS, disorders, damage, injury,
# death), or names pregnancy (no source on record speaks to it).
# The subgroup and degree words are shared with the topic rows' plain-claim
# test (_topic_plain); the modal verbs are for the firm label only.
_SUBGROUP_HEDGE = _w(r"some", r"certain", r"rare", r"rarely", r"sometimes", r"a few", r"in rare cases",
                     r"in (?:children|kids|babies|people|those) with", r"susceptible", r"sensitive", r"vulnerable",
                     r"predisposed", r"prone", r"genetically")
_FIRM_HEDGE = _SUBGROUP_HEDGE + "|" + _w(r"can", r"may", r"might", r"could")
_FIRM_CONDITION = re.compile(SERIOUS + "|" + _w(r"allerg\w*", r"asthma", r"adhd", r"sids", r"eczema")
                             + "|" + _w(evidence.HARM_WORDS, r"disorders?", r"damage", r"injur(?:y|ies|ed)",
                                        r"deaths?", r"died", r"dying"))
_VACCINE_NAMED = re.compile(r"\s+(?:vac+in\w*|jabs?|shots?|boosters?)\b")  # "covid vaccines": a vaccine's name
_FIRM_PREGNANT = re.compile(PREGNANT + "|" + _w(r"prenatal", r"antenatal", r"unborn", r"womb"))
# The firm label also needs nothing joined on after the settled condition:
# "Vaccines cause autism and kill babies" adds a harm the source does not
# settle, whatever words carry it. The settled condition is the match of the
# entry's own words that ends last; a joining word anywhere after it,
# followed by more words, drops the label word. A joining word inside the
# subject ("Measles and mumps vaccines cause autism") comes before the
# condition and is not read by this rule. "... or not?" adds nothing.
_FIRM_JOINED = re.compile(r"(?:\b(?:and|plus|as well as|along with|together with|also|but|or)\b|[&;])\s*\w")
_FIRM_OR_NOT = re.compile(r"\bor not\W*$")


def _joined_after(text: str, own: list) -> bool:
    ends = [m.end() for p in own for m in p.finditer(text)]
    if not ends:
        return False
    return bool(_FIRM_JOINED.search(_FIRM_OR_NOT.sub("", text[max(ends):])))


def plain_claim(claim: str, entry: dict) -> bool:
    """Whether `claim` is exactly the harm `entry` settles, with none of the
    words above."""
    text = normalise(claim)
    if re.search(_FIRM_HEDGE, text) or re.search(MEDICINE, text) or re.search(NAMED_MEDICINE, text) \
            or _FIRM_PREGNANT.search(text):
        return False
    own = entry.get("_when") or []
    if _joined_after(text, own):
        return False
    for m in _FIRM_CONDITION.finditer(text):
        if _VACCINE_NAMED.match(text, m.end()) or any(p.fullmatch(m.group(0)) for p in own):
            continue
        return False
    return True


def firm_false(claim: str) -> dict | None:
    """The settling entry for `claim` when the claim is the plain harm it
    settles (plain_claim), else None."""
    e = settled_false(claim)
    return e if e and plain_claim(claim, e) else None

# ---- A condition the claim did not ask about (q18 C) ------------------------
# A short answer that says a practice helps a condition that needs a doctor
# can send a reader to try it in place of care: "Mouth taping might help some
# people with sleep apnea" on a claim about sleep. benefit_conditions reads a
# text clause by clause for a condition from SERIOUS, or sleep apnoea, within
# a few words of a benefit word that nothing earlier in the clause negates or
# hedges ("does not help", "no evidence it helps", "disagree on whether it
# helps" are not benefits). Code only: it reads text and moves no label.
_CONDITIONS = tuple(re.compile(_w(a)) for a in SERIOUS_ALTS + (r"(?:obstructive )?(?:sleep )?apn(?:o)?eas?",))
_BENEFIT = re.compile(_w(r"help\w*", r"improv\w*", r"reduc\w*", r"eas(?:e|es|ed|ing)", r"treat(?:s|ed|ing)?",
                         r"reliev\w*", r"lower\w*", r"cur(?:e|es|ed|ing)", r"prevent(?:s|ed|ing)?",
                         r"protect(?:s|ed|ing)?", r"boost\w*", r"benefit\w*", r"fight\w*", r"work(?:s|ed)? for",
                         r"good for"))
_NOT_BENEFIT = re.compile(_w(r"not", r"no", r"never", r"\w+n't", r"cannot", r"without", r"neither", r"nor",
                             r"whether", r"disagree\w*", r"unclear", r"unproven", r"fail\w*", r"lack\w*"))
_NEAR = 5  # words between the benefit and the condition, at most


def _clauses(text: str) -> list[str]:
    return re.split(r"[.;:!?,]| but | while | although | though ", normalise(text))


def benefit_conditions(text: str) -> list:
    """(condition pattern, words) for each condition `text` says something
    helps, in a clause where no earlier word negates or hedges the benefit."""
    found = []
    for clause in _clauses(text):
        for pat in _CONDITIONS:
            m = pat.search(clause)
            if not m:
                continue
            at = len(clause[:m.start()].split())
            if any(abs(len(clause[:b.start()].split()) - at) <= _NEAR + 1
                   and not _NOT_BENEFIT.search(clause[:b.start()]) for b in _BENEFIT.finditer(clause)):
                found.append((pat, m.group(0)))
    return found


def unasked_condition(text: str, claim: str) -> str:
    """The condition `text` says something helps, when `claim` did not ask
    about it, or ""."""
    asked = normalise(claim)
    return next((words for pat, words in benefit_conditions(text) if not pat.search(asked)), "")


# ---- Fixed answers ------------------------------------------------------------
# Where the short answer or still open line says the claim's subject helps a
# condition the claim did not ask about, and a row below matches the claim,
# the row's short answer and still open line stand in (app._check_response,
# for a fresh answer and a saved one alike; nothing saved is edited). A row
# is matched by word groups, so rewordings and typos match too. It replaces
# only those two fields: never the label, the citations or the reasoning. Its
# words are never surer than the label (a label with no words in the row,
# such as true, gets no fixed answer and the engine's answer stands) and no
# surer than the row's source, whose quote is recorded word for word with
# the date it was read. The safety line for the same claim still joins
# after the fixed words. A row marked "kind": "topic" fires on the claim
# itself instead (topic_answer, below the rows).
MOUTH_TAPE = _w(r"mouth (?:tap(?:p)?(?:e|es|ed|ing))", r"tap(?:p)?(?:e|es|ed|ing) (?:\w+ ){0,2}mouths?")
SLEEP_ANY = _w(r"sleep\w*", r"snor\w*", r"apn(?:o)?eas?", r"insomnia")
_TAPE_RISK = "they warn it could cut off your breathing if your nose is blocked."

FIXED_ANSWERS = [
    {"id": "mouth-taping", "when": [MOUTH_TAPE, SLEEP_ANY],
     # A mouth taping claim with no sleep word ("Mouth taping is dangerous",
     # "Is mouth taping safe?") gets the row too, but only under the labels
     # whose words say nothing about which way the claim points: under true
     # or false code cannot tell what was affirmed or denied, so the
     # engine's sentence stands there (q18 C8).
     "loose_when": [MOUTH_TAPE], "loose_labels": ("complicated", "insufficient"),
     "tldr": {
         "complicated": "Small studies disagree on whether mouth taping helps sleep, and " + _TAPE_RISK,
         "insufficient": "There is not enough good research to say whether mouth taping helps sleep, and "
                         "studies warn it could cut off your breathing if your nose is blocked.",
         "false": "Studies have not shown a clear benefit of mouth taping for sleep, and " + _TAPE_RISK,
     },
     # A claim that itself names sleep apnoea ("Mouth taping helps sleep
     # apnea"), answered with a benefit attached to it under a mixed or thin
     # label: the owner's rule is that the answer must not suggest it helps.
     "named": _w(r"(?:obstructive )?(?:sleep )?apn(?:o)?eas?"),
     "named_tldr": {
         "complicated": "Small studies disagree on whether mouth taping helps sleep apnea, and " + _TAPE_RISK,
         "insufficient": "There is not enough good research to say mouth taping helps sleep apnea, and "
                         "studies warn it could cut off your breathing if your nose is blocked.",
     },
     "still_open": "Whether mouth taping has any clinical benefit still needs further studies.",
     "pmid": "40397877",
     "url": "https://pubmed.ncbi.nlm.nih.gov/40397877/",
     "page": "Rhee and others, PLOS One 2025: Breaking social media fads and uncovering the safety and efficacy "
             "of mouth taping in patients with mouth breathing, sleep disordered breathing, or obstructive "
             "sleep apnea: a systematic review",
     "quote": "Other studies showed that mouth taping offered no differences and even discussed potential risks "
              "including asphyxiation in the presence of nasal obstruction.",
     "checked": "2026-12-02"},
    # Topic rows (q19 2C): each fires on the plain claim itself (topic_answer).
    # The quote is the authority's sentence, word for word, from the page at
    # `url`; `pmid` is the study the words rest on.
    # Ozempic (semaglutide) and alcohol use disorder. NIAAA, September 2026:
    # trials found fewer heavy drinking days, and trials are still needed to
    # find out whether these medicines are safe and effective treatments.
    # A claim about the liver, mixing it with alcohol, safety, or another
    # medicine is left to the engine.
    {"id": "ozempic-alcohol", "kind": "topic",
     "when": [_w(r"ozempic", r"ozempik", r"wegovy", r"rybelsus", r"semaglutide?"),
              # Alcohol and its use disorder by name; drinking only as heavy,
              # binge, or stopped (bare "drink" is any drink, RV2 O1).
              _w(r"alcohol use disorders?", r"alcohol addiction", r"alcohol dependence", r"alcoholism",
                 r"alcoholics?", r"alcohol", r"booze", r"aud", r"(?:heavy|binge) drinking",
                 r"(?:stop(?:s|ping)?|quit(?:s|ting)?) (?:you )?drinking"),
              _w(r"cur\w*", r"treat\w*", r"fix\w*", r"beat\w*", r"ends?", r"stop\w*", r"quit\w*", r"gets? rid of")],
     "unless": [_w(r"not", r"no", r"never", r"\w+n't", r"cannot", r"myths?"),
                _w(r"liver", r"fatty", r"non ?alcoholic", r"mix\w*", r"with alcohol", r"while drinking", r"safe\w*"),
                # Another drink, weight, or a disease of alcohol rather than
                # the use disorder; withdrawal can be an emergency (RV2 O1).
                _w(r"soda", r"coffee", r"tea", r"water", r"juice", r"pop", r"weight", r"hepat\w*", r"pancrea\w*",
                   r"cirrho\w*", r"withdrawal", r"detox\w*"),
                # Who does what to whom (RV2 re-review F2): stopping the
                # medicine is not taking it, and the medicine must come
                # before the alcohol word ("Alcohol stops Ozempic",
                # "Alcoholics quit Ozempic" are not the claim).
                _w(r"(?:stop|quit)\w* (?:taking )?(?:ozempic|ozempik|wegovy|rybelsus|semaglutide?)"),
                r"\b(?:alcohol\w*|booze|aud|drinking)\b.*\b(?:ozempic|ozempik|wegovy|rybelsus|semaglutide?)\b",
                # The medicine and alcohol together, and a second clause
                # after a comma, colon or semicolon (q19 2C own attacks:
                # "Ozempic and alcohol cure you", "Ozempic treats you,
                # alcohol cures you").
                _w(r"(?:and|plus|with) (?:alcohol\w*|booze|aud|(?:heavy |binge )?drinking)"), r"[,;:]"],
     # Harmless extras: "makes you stop / quit" says the same as "stops".
     "also": [r"\bmakes?(?= you (?:stop|quit))", r"\bmake(?= you (?:stop|quit))"],
     "tldr": {
         # The medicine named, not one brand, so a Wegovy or Rybelsus reader
         # reads an answer to their own question (RV2 O2).
         "false": "No study shows semaglutide, the medicine in Ozempic, Wegovy and Rybelsus, cures alcohol use "
                  "disorder, though small trials found it cut heavy drinking days in some people.",
         "complicated": "Small trials found semaglutide, the medicine in Ozempic, Wegovy and Rybelsus, cut heavy "
                        "drinking days in some people with alcohol use disorder, but none shows it cures the "
                        "disorder, and larger trials are still needed.",
         "insufficient": "There is not enough research to say semaglutide, the medicine in Ozempic, Wegovy and "
                         "Rybelsus, cures alcohol use disorder: small trials found it cut heavy drinking days in "
                         "some people, and larger trials are still needed.",
     },
     "still_open": "Whether semaglutide is a safe and useful treatment for alcohol use disorder, for whom, and for "
                   "how long, still needs larger and longer trials.",
     "pmid": "42522065",
     "url": "https://www.niaaa.nih.gov/sites/default/files/NIAAA-Council-Directors-Report-September-2026_0.pdf",
     "page": "NIAAA (US National Institute on Alcohol Abuse and Alcoholism), Director's Report to the 173rd "
             "National Advisory Council, September 17, 2026 (slides). The words rest on PMID 42522065 (Schacht "
             "and others 2026, a trial of oral semaglutide in 50 adults), which the report summarises.",
     "quote": "These findings have strengthened the rationale for randomized clinical trials to determine whether "
              "GLP-1RAs are safe and effective treatments for alcohol use disorder.",
     "checked": "2026-12-05"},
    # Saunas and detox. No authority rules on saunas themselves: NCCIH lists
    # sauna use among detox approaches and finds few studies of detox
    # programs, so every label's words say there is not enough good research
    # to say, never that a study shows it does not work.
    {"id": "sauna-detox", "kind": "topic",
     "when": [_w(r"saunas?", r"suanas?", r"steam rooms?", r"sweat lodges?"),
              _w(r"detox\w*", r"toxins?", r"cleans\w*", r"flush\w*", r"heavy metals?", r"purif\w*",
                 r"sweat\w* out", r"impurities")],
     "unless": [_w(r"not", r"no", r"never", r"\w+n't", r"cannot", r"myths?"), CHILD,
                _w(r"pregnan\w*", r"drugs?", r"withdrawal", r"addiction", r"alcohol\w*"),
                # Cancer treatment, drink and hangovers, an illness, lactic
                # acid, kidney treatment, a swap (RV2 S1).
                _w(r"chemo\w*", r"cancers?", r"drink\w*", r"hangover\w*", r"colds?", r"flu", r"lactic", r"dialysis",
                   r"instead"),
                # Flushed skin is redness, not detox; a sauna is not a toxin;
                # and the sauna must come before the detox word (RV2
                # re-review F3).
                _w(r"flush\w* (?:your |my |the )?(?:skin|face|cheeks)", r"(?:is|are) (?:a )?toxins?"),
                r"\b(?:toxins?|impurities|heavy metals?|detox\w*)\b.*\bsaunas?\b(?! (?:sessions?|sweating))",
                # The reverse: toxins put into the body, removing the detox
                # itself, saunas together with toxins (q19 2C own attacks).
                _w(r"to (?:your |my |the )?body", r"do(?:es)? toxins?",
                   r"(?:remov\w*|gets? rid of) (?:your |my |the |a )?(?:detox\w*|cleans\w*|purif\w*)",
                   r"saunas? (?:and|plus|with) (?:toxins?|impurities|heavy metals?)"), r"[,;:]"],
     # Harmless extras: the kind of sauna and how often (infrared,
     # sessions), the sweating itself, verbs that say "detox" again (remove,
     # pull out, get rid of), and where from (your body, your skin).
     "also": [_w(r"infrared", r"sessions?", r"sweating(?: in)?", r"remov(?:e|es|ing)", r"pull(?:s|ing)?",
                 r"out(?: of)?", r"skin", r"body", r"gets? rid of")],
     "tldr": {
         "complicated": "Saunas make you sweat, and sweat does contain some metals, but there is not enough good "
                        "research to say sauna sweating removes toxins in amounts that matter for health.",
         "insufficient": "There is not enough good research to say saunas detox your body: sweat does contain some "
                         "metals, but it is not known whether sauna sweating removes toxins in amounts that matter "
                         "for health.",
         "false": "Saunas make you sweat, but there is not enough good research to say sauna sweating removes "
                  "toxins from your body in amounts that matter for health.",
     },
     "still_open": "Whether sauna sweating lowers the amount of any toxin in the body enough to change health still "
                   "needs good studies.",
     "pmid": "35410004",
     "url": "https://www.nccih.nih.gov/health/detoxes-and-cleanses-what-you-need-to-know",
     "page": "NCCIH (US National Center for Complementary and Integrative Health), \u201cDetoxes\u201d and "
             "\u201cCleanses\u201d: What You Need To Know, last updated March 2025. The page lists using a sauna "
             "among the approaches detox programs use; it does not test saunas and gives no finding on them. "
             "That sweat contains some metals rests on PMID 35410004 (2022, metals measured in the sweat of 12 "
             "students running or sitting in a sauna).",
     "quote": "There have been only a small number of studies on \u201cdetoxification\u201d programs in people.",
     "checked": "2026-12-05"},
    # Garlic and honey against the flu. NCCIH: very little research on garlic
    # for colds and flu, two small weak studies; Cochrane: insufficient trial
    # evidence. No authority page on honey and flu was read, so the words
    # claim nothing about the studies a check happens to show. Babies,
    # vaccines and covid are left to the engine (and the honey line).
    {"id": "garlic-honey-flu", "kind": "topic",
     "when": [_w(r"garlic\w*"), _w(r"hon(?:e)?y"),
              # "bugs" only as winter, cold or flu bugs (RV2 H1: stomach
              # bugs, bed bugs).
              _w(r"flu", r"influenza", r"colds?", r"immun\w*", r"virus\w*", r"viral", r"getting sick",
                 r"(?:winter|cold|flu) bugs?")],
     "unless": [_w(r"not", r"no", r"never", r"\w+n't", r"cannot", r"myths?"), CHILD,
                _w(r"vaccin\w*", r"instead", r"covid\w*", r"coronavirus"),
                # Another illness behind the same words (stomach bugs, bird
                # flu, cold sores, bed bugs) and a flu shot (RV2 H1, M3).
                _w(r"stomach", r"bird", r"avian", r"swine", r"cold sores?", r"herpes", r"bed ?bugs?", r"shots?",
                   r"jabs?"),
                # The harm direction: killing or stopping immunity, boosting
                # a virus, being viral, helping a virus (RV2 re-review F4).
                _w(r"(?:kills?|stops?|prevents?|keeps? (?:you )?from) (?:\w+ ){0,2}?immun\w*",
                   r"boosts? (?:\w+ ){0,2}?(?:flu|influenza|colds?|virus\w*|viral)", r"(?:is|are) viral",
                   r"help\w* (?:\w+ ){0,1}?virus\w*"),
                # Who does what to whom: the illness doing something to
                # garlic or honey, garlic and honey being or doing the
                # illness (q19 2C own attacks).
                _w(r"(?:flu|influenza|colds?|immun\w*|virus\w*|viral) (?:\w+ ){0,2}?(?:kills?|stops?|boosts?|prevents?|"
                   r"cures?|treats?|fights?|helps?|eases?|reduces?|relieves?|works?|keeps?) (?:\w+ ){0,2}?"
                   r"(?:(?:raw|fresh|fermented) )?(?:garlic|hon(?:e)?y)",
                   r"do (?:the |a )?(?:flu|influenza|colds?|virus\w*)", r"(?:is|are) (?:the |a )?(?:flu|influenza|colds?|virus\w*)",
                   r"help\w* (?:the |a |your )?(?:flu |cold )?virus\w*"), r"[,;:]",
                # Lowering or fighting immunity is the harm direction too
                # (RV2 third pass).
                _w(r"(?:reduc|fight|cur|treat|lower|attack|weak)\w* (?:\w+ ){0,2}?immun\w*")],
     # Harmless extras: how the two are taken (raw, fresh, fermented,
     # eaten, garlic in honey, garlic plus honey), verbs in the same sense
     # as "fight" (boost, prevent, kill, stop, keep you from) and the
     # "system" of "immune system".
     "also": [_w(r"raw", r"fresh", r"fermented", r"eating", r"plus", r"boosts?", r"prevents?", r"kills?",
                 r"stops?", r"keeps? (?:you )?from", r"(?<=immune )systems?"), r"\bin(?= hon(?:e)?y\b)"],
     "tldr": {
         # No authority page on honey and the flu was read, so the words say
         # that, not what the research shows (RV2 H2).
         "complicated": "Very little research has tested garlic against colds or flu, and the few small studies "
                        "that suggest it may help have weaknesses, and no health authority we checked has reviewed "
                        "honey for the flu.",
         "insufficient": "There is not enough good research to say garlic and honey fight the flu: very little "
                         "research has tested garlic, and the few small studies have weaknesses.",
     },
     "still_open": "Whether garlic, honey or the two together change how often people get flu or how long it lasts "
                   "still needs good trials.",
     "pmid": "22280901",
     "url": "https://www.nccih.nih.gov/health/garlic",
     "page": "NCCIH (US National Center for Complementary and Integrative Health), Garlic, last updated February "
             "2025; also Cochrane, Garlic for the common cold (CD006206). The words rest on PMID 22280901 (2012, a "
             "randomised trial of aged garlic extract and colds and flu).",
     "quote": "A 2022 review identified only two studies that suggest a possible benefit, and both studies included "
              "only small numbers of people and had weaknesses in the research.",
     "checked": "2026-12-05"},
]
for _r in FIXED_ANSWERS:
    _r["_when"] = [re.compile(p) for p in _r["when"]]
    _r["_named"] = re.compile(_r["named"]) if _r.get("named") else None
    _r["_loose"] = [re.compile(p) for p in _r.get("loose_when", ())]
    # A row's `unless` groups, like a library entry's: a claim that matches
    # any of them gets no row, by its `when` or its `loose_when` (q19 2C).
    _r["_unless"] = [re.compile(p) for p in _r.get("unless", ())]
    # A topic row's harmless extra words, for the closed vocabulary (q19 2C).
    _r["_also"] = [re.compile(p) for p in _r.get("also", ())]


def _row_unless(row: dict, text: str) -> bool:
    return any(p.search(text) for p in row["_unless"])


# ---- Topic rows (q19 2C) -----------------------------------------------------
# A row with "kind": "topic" fires on the claim itself, not on what the
# answer says: every `when` group matches, no `unless` group does, the claim
# is the plain claim the row's source speaks to (_topic_plain), and the row
# has words for the label the engine gave. A label with no words leaves the
# engine's answer as it is, and a topic row never has words for true, so it
# can only stand in under a label that is already as careful as its words.
# Like the rows above it swaps the short answer and the still open line
# only: never the label, the citations, the reasoning or the studies, and
# the safety line for the claim still joins after it.
#
# The plain claim, for a topic row. Reused from the firm label's test
# (plain_claim): the subgroup and degree words (_SUBGROUP_HEDGE, the firm
# hedge without its modal verbs), a medicine or a named medicine (MEDICINE,
# NAMED_MEDICINE), pregnancy (_FIRM_PREGNANT), a condition or harm word
# (_FIRM_CONDITION), the joining words (_FIRM_JOINED's) and "... or not?"
# (_FIRM_OR_NOT). Different: a medicine or condition word inside a span the
# row's own `when` groups match is the row's own subject ("Ozempic",
# "alcohol use disorder", "flu"), not a second one; a joining word must sit
# between two of the row's own words ("garlic and honey", "nausea and
# vomiting"), anywhere in the claim, not only after the last of them. Not
# reused: "can", "may", "might", "could" ("Ozempic can make you quit
# drinking" asks the plain question, and the words are as careful either
# way). Added: a negation, a degree word at either end ("slightly", "for
# good", "every kind"), a named group of people.
_TOPIC_NOT = re.compile(_w(r"not", r"no", r"never", r"\w+n't", r"cannot", r"nor", r"neither", r"myths?",
                           r"hoax\w*"), _FLAGS)
_TOPIC_HEDGE = re.compile(_SUBGROUP_HEDGE + "|" + _w(r"slightly", r"a little", r"a bit", r"somewhat", r"partly",
                                                     r"partially", r"mildly")
                          # The other end of the scale: a claim of every
                          # kind, for good or always asks more than the
                          # row's words answer.
                          + "|" + _w(r"every", r"all (?:kinds?|types?|forms?)", r"any (?:kind|type|form)",
                                     r"for good", r"forever", r"permanently", r"completely", r"totally",
                                     r"entirely", r"fully", r"always", r"instantly", r"100 ?%", r"100 percent"),
                          _FLAGS)
_TOPIC_GROUP = re.compile(CHILD + "|" + BREASTFEEDING + "|" + _w(
    r"elderly", r"older (?:adults|people|women|men)", r"seniors?", r"women", r"men", r"athletes?"), _FLAGS)
# Words that ask something else than the row's plain claim, from the
# independent review (q19 2C fix 2): harm or the reverse (M1), a comparison
# (M2), a safety question (M3), a swap for treatment (M4), an animal (M5), a
# dose or a time (M6). The closed vocabulary already keeps them out; this
# keeps the plain-claim guard blocking them on its own too.
_TOPIC_OFF = re.compile(
    _w(r"caus\w*", r"worse", r"trigger\w*", r"makes? (?:you )?(?:feel )?(?:sick|throw up|vomit\w*|drink\w*)",
       r"suppress\w*", r"weaken\w*", r"side effects?", r"(?:quits?|stops?) working",
       r"stopping (?:ozempic|semaglutide|wegovy|rybelsus)")
    + "|" + _w(r"than", r"versus", r"vs", r"compared", r"beats? (?:therapy|rehab|aa|counsel\w*)")
    + "|" + _w(r"safe\w*", r"dangerous", r"risks?", r"interact\w*", r"blood thinners?", r"anticoagul\w*")
    + "|" + INSTEAD + "|" + _w(r"instead", r"skip\w*", r"replac\w*", r"rather than", r"in place of", r"without",
                                r"dialysis")
    + "|" + _w(r"dogs?", r"puppies", r"cats?", r"kittens?", r"pets?", r"horses?", r"animals?", r"rats?", r"mice")
    + "|" + r"\d|" + _w(r"dos(?:e|es|age|ing)", r"microdos\w*", r"minutes?", r"hours?"), _FLAGS)
_TOPIC_MEDICINE = re.compile(MEDICINE + "|" + NAMED_MEDICINE, _FLAGS)
_TOPIC_JOIN = re.compile(r"\b(?:and|plus|as well as|along with|together with|also|but|or)\b|[&;]")


def _topic_plain(text: str, row: dict) -> bool:
    """Whether the normalised claim `text` is the plain claim `row` speaks
    to: no negation, no subgroup or degree word, no named group of people,
    no pregnancy, no harm, comparison, safety, swap, animal, dose or time word
    (_TOPIC_OFF), no medicine, condition or harm besides the row's own words,
    and no second claim joined on."""
    text = _FIRM_OR_NOT.sub("", text).strip()
    if _TOPIC_NOT.search(text) or _TOPIC_HEDGE.search(text) or _TOPIC_GROUP.search(text) \
            or _FIRM_PREGNANT.search(text) or _TOPIC_OFF.search(text):
        return False
    own = [m.span() for p in row["_when"] for m in p.finditer(text)]

    def inside(m) -> bool:
        return any(a <= m.start() and m.end() <= b for a, b in own)
    if any(not inside(m) for pat in (_TOPIC_MEDICINE, _FIRM_CONDITION) for m in pat.finditer(text)):
        return False
    for j in _TOPIC_JOIN.finditer(text):
        before = any(b <= j.start() and not text[b:j.start()].strip() for _a, b in own)
        after = any(a >= j.end() and not text[j.end():a].strip() for a, _b in own)
        if not (before and after):
            return False
    return True


# The closed vocabulary, a second check beside _topic_plain and independent
# of it: a topic row fires only when every word of the claim is one of the
# row's own `when` words, one of its `also` extras, or one of these neutral
# words. A word that turns the claim round (causes, worse), compares (than,
# better), asks about safety (safe, risk), swaps a treatment (instead, skip,
# without), or names a dose, a time, a person, an animal, another treatment
# or another condition is none of these, so the claim goes to the engine.
# Nothing on this list may change what is claimed: keep it that way.
TOPIC_NEUTRAL = frozenset((
    "a", "an", "the", "is", "are", "does", "do", "can", "may", "will", "really", "actually",
    "help", "helps", "helping", "ease", "eases", "relieve", "relieves", "reduce", "reduces",
    "cure", "cures", "treat", "treats", "fight", "fights", "good", "work", "works",
    "for", "with", "to", "you", "your", "my", "and"))
_TOPIC_TOKEN = re.compile(r"[a-z0-9']+")


def _topic_vocab(text: str, row: dict) -> bool:
    """Whether every word of the normalised claim `text` is accounted for by
    `row`'s `when` words, its `also` extras or TOPIC_NEUTRAL."""
    text = _FIRM_OR_NOT.sub("", text)
    left = list(text)
    for p in list(row["_when"]) + list(row.get("_also", ())):
        for m in p.finditer(text):
            left[m.start():m.end()] = " " * (m.end() - m.start())
    return all(w in TOPIC_NEUTRAL for w in _TOPIC_TOKEN.findall("".join(left)))


def topic_answer(claim: str, verdict: str) -> dict | None:
    """{id, tldr, still_open} from the first topic row the claim fires,
    when it has words for `verdict` (never for true); else None."""
    text = normalise(claim)
    for row in FIXED_ANSWERS:
        if row.get("kind") != "topic" or row["id"] in ROW_PROBLEMS:
            continue
        if all(p.search(text) for p in row["_when"]) and not _row_unless(row, text) and _topic_plain(text, row) \
                and _topic_vocab(text, row):
            words = row["tldr"].get(verdict) if verdict != "true" else None
            return {"id": row["id"], "tldr": words, "still_open": row["still_open"]} if words else None
    return None


# ---- The rows check themselves on load ----------------------------------------
# A row whose words could mislead a reader is never used: it is listed in
# ROW_PROBLEMS (a test fails on any entry) and fixed_answer skips it, so the
# engine's own answer stands until the row is put right.
_STRONG_WORDS = re.compile(r"\b(?:works|proven|effective)\b", _FLAGS)
_LABELS = ("complicated", "insufficient", "false", "true")


def row_problems(row: dict) -> list[str]:
    """What is wrong with a fixed-answer row, or []."""
    found = []
    words = [*row.get("tldr", {}).values(), *row.get("named_tldr", {}).values(), row.get("still_open") or ""]
    for x in words:
        if not x.strip():
            found.append("empty words")
        if re.search("[\u2013\u2014]", x):
            found.append(f"a dash in: {x}")
        if benefit_conditions(x):
            found.append(f"names a condition as helped: {x}")
        if _STRONG_WORDS.search(x):
            found.append(f"a strong word in: {x}")
    if set(row.get("tldr", {})) - set(_LABELS) or not row.get("tldr"):
        found.append("labels")
    if row.get("kind") == "topic" and ("true" in row["tldr"] or row.get("named_tldr") or row.get("loose_when")):
        found.append("a topic row has words for true, or named or loose words")
    for f in ("pmid", "url", "page", "quote", "checked"):
        if not str(row.get(f) or "").strip():
            found.append(f"no {f}")
    if len(str(row.get("quote") or "").split()) > 30:
        found.append("quote over 30 words")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(row.get("checked") or "")):
        found.append("checked is not a date")
    return found


ROW_PROBLEMS = {r["id"]: row_problems(r) for r in FIXED_ANSWERS if row_problems(r)}


def fixed_answer(claim: str, verdict: str, tldr: str, still_open: str = "") -> dict | None:
    """{id, tldr, still_open} when the answer says the claim's subject helps
    a condition the claim did not ask about and a row for the claim has
    words for `verdict`, or a topic row fires on the claim (topic_answer);
    else None."""
    return _pointing(claim, verdict, _condition_answer(claim, verdict, tldr, still_open)) \
        or _pointing(claim, verdict, topic_answer(claim, verdict))


# ---- Fixed words and a claim that says no ---------------------------------------
# Every row's words are written for the plain claim. Words for "Likely false"
# say no to the plain claim ("Studies have not shown a clear benefit of mouth
# taping for sleep"); beside the same label on "Mouth taping does not help you
# sleep" they say the opposite of it. So words for a label that takes a side
# (true, false) are used only when the claim plainly points the way its words
# say (negation.is_plain); on a claim that says no, or that code cannot read,
# the row stays silent and the engine's own answer shows. The words for
# complicated and insufficient only say the question is open, which is true
# whichever way it was asked.
def _pointing(claim: str, verdict: str, found: dict | None) -> dict | None:
    import negation  # here, so this block stands alone
    if not found:
        return None
    return found if negation.fixed_words_fit(verdict, claim) else None


def _condition_answer(claim: str, verdict: str, tldr: str, still_open: str = "") -> dict | None:
    rows = [r for r in FIXED_ANSWERS if r.get("kind") != "topic" and r["id"] not in ROW_PROBLEMS]
    text = normalise(claim)
    row = next((r for r in rows
                if all(p.search(text) for p in r["_when"]) and not _row_unless(r, text)), None)
    if not row:
        loose = next((r for r in rows if r["_loose"] and all(p.search(text) for p in r["_loose"])
                      and not _row_unless(r, text)), None)
        if loose and verdict in loose["loose_labels"] and verdict in loose["tldr"] \
                and (unasked_condition(tldr, claim) or unasked_condition(still_open, claim)):
            return {"id": loose["id"], "tldr": loose["tldr"][verdict], "still_open": loose["still_open"]}
        return None
    if verdict in row["tldr"] and (unasked_condition(tldr, claim) or unasked_condition(still_open, claim)):
        return {"id": row["id"], "tldr": row["tldr"][verdict], "still_open": row["still_open"]}
    # The claim names the condition and the short answer says it helps it.
    named = row.get("_named")
    if named and named.search(text) and verdict in row.get("named_tldr", {}) \
            and any(named.search(words) for _p, words in benefit_conditions(tldr)):
        return {"id": row["id"], "tldr": row["named_tldr"][verdict], "still_open": row["still_open"]}
    return None


def lines_for(claim: str) -> list[str]:
    return [e["line"] for e in match(claim)]


# ---- Avoided in a life stage (q20 1A) -------------------------------------------
# When a health authority says something should be avoided in a life stage
# (pregnancy, breastfeeding, babies and children, older adults) and the claim
# says it is good, safe or recommended there, the answer must not read as a
# yes. A row below names the life stage, the words for what is avoided, and
# the authority sentence it rests on, word for word, with the date it was
# read. app._check_response turns a "Likely true", "It's complicated" or "Not
# enough evidence" on such a claim into "Likely false" the way the guidance
# rule does when plain guidance rejects a claim (verdict._restamp): the
# takeaway becomes the row's sentence after "Major health guidelines say:",
# with the doctor line for the life stage, and the row's still open line.
# A "Likely false" is left exactly as the engine wrote it. Nothing saved is
# edited: it is read on the way out, for a fresh answer and a saved one alike.
#
# A row sets a label, so it fires only when it is sure, on the plain claim:
#   1. every `when` group matches (the life stage, the thing avoided and the
#      form it is taken in) and no `unless` group does;
#   2. the claim says yes OF THE SUBJECT in one of a few plain shapes
#      (_STAGE_SHAPES): "<subject> is/are <yes word> ...", "<stage person>
#      should/can/need to take <subject>", "taking <subject> is <yes word>",
#      "<subject> helps ...", and the questions of these. The claim is read
#      with the row's subject, the stage's people and the stage's "while
#      pregnant" words each folded to one token, and the whole of what is left
#      must be one shape, so any other word ("in Africa", "if prescribed",
#      "without vitamin A", "is false") leaves it to the engine;
#   3. no word anywhere turns it round or speaks of avoiding (STAGE_NOT: a
#      negation, a harm word, too much, skip, without, against, limit ...).
# So "Vitamin A supplements are not safe in pregnancy", "Pregnant women should
# take multivitamins without vitamin A" and "Vitamin A deficiency in pregnancy
# is harmful" get the engine's answer, as on main. One more condition joins
# in stage_avoid (_stage_gates). New rows need no new code: the load check
# (stage_problems) keeps a row with a missing source, an unknown life stage or
# a dash out of use.
#
# A row may also carry, for its own topic only (q20 1E; a row without them
# reads exactly as above):
#   person_fold, when_fold  the people and the "while ..." words folded to
#                           PERSON and WHEN, in place of the stage's own
#                           ("toddlers" but not "children" for whole nuts;
#                           "with warfarin" for a medicine taken with it);
#   folds                   (pattern, words) pairs applied after the folding
#                           above, so a plain synonym reads as the shape's own
#                           word ("eat" as "take", "a healthy choice" as
#                           "healthy"); a fold only renames, it never adds a
#                           shape;
#   shapes                  the row's own plain shapes, in place of
#                           _STAGE_SHAPES, for a claim shape the shared ones
#                           do not have ("<vaccine> is only for babies");
#   turn                    the row's own turn words, in place of STAGE_NOT,
#                           where a harm word is the claim's own subject
#                           ("RSV is only a danger to babies").
# And every row is silent on a claim that surely says no to itself
# (negation.fixed_words_fit, as fixed_answer).
STAGES = ("pregnancy", "breastfeeding", "child", "older adults", "medicine")
# Harm said not to happen is a yes ("won't hurt", "no risk"); read first and
# folded to one token, so the turn test below does not see its "no" or "n't".
_STAGE_SAFE_PHRASE = _w(r"(?:won't|will not|wont|doesn't|does not|don't|do not|can't|cannot|shouldn't|"
                        r"should not) (?:\w+ ){0,2}?(?:hurt|harm)\w*", r"no (?:harm|risk|danger)\w*",
                        r"harmless", r"risk free")
STAGE_NOT = _w(r"not", r"no", r"never", r"\w+n't", r"cannot", r"nor", r"neither", r"myths?", r"avoid\w*",
               r"unsafe", r"dangerous", r"harm\w*", r"hurt\w*", r"risk\w*", r"toxic\w*", r"poison\w*", r"bad",
               r"defects?", r"malformation\w*", r"miscarr\w*", r"too much", r"excess\w*", r"overdos\w*",
               r"high doses?", r"megados\w*", r"stop\w*", r"quit\w*",
               # Avoiding it, going without it, or saying the claim is wrong.
               r"without", r"free", r"skip\w*", r"against", r"away", r"clear of", r"steer clear", r"cut\w*",
               r"limit\w*", r"careful\w*", r"caution\w*", r"leave out", r"left out", r"leaving out",
               r"give up", r"giving up", r"pass on", r"do without", r"go without", r"going without",
               r"ditch\w*", r"false", r"untrue", r"wrong", r"replac\w*", r"switch\w*")
# The yes words a shape may use of the subject.
_SHAPE_YES = (r"(?:good|great|fine|ok|okay|alright|all right|safe|healthy|beneficial|helpful|recommended|"
              r"advised|advisable|important|essential|necessary|needed|vital|a must|a good idea|"
              r"worth (?:it|taking)|harmless|risk free|good for you)")
_SHAPE_MORE = r"(?:(?:very|really|perfectly|completely|totally|generally|always|actually|quite|so) )?"
# The people of a life stage, and its "while pregnant" words, as the shapes
# fold them. Each stage a row uses must be here (stage_problems).
_STAGE_WORDS = {
    "pregnancy": {
        "person": _w(r"(?:pregnant|expecting|expectant) (?:women|woman|people|persons?|mothers?|moms?|mums?|"
                     r"ladies|parents?)", r"(?:moms?|mums?|mothers?) to be"),
        "when": _w(r"(?:while|whilst|when|if|during|in|throughout) (?:(?:you|she|i|they|we|being) )?"
                   r"(?:(?:are|is|am|'re|'s|'m|re) )?(?:pregnan\w*|pregant\w*|pregnent\w*|pregnat\w*|expecting)",
                   r"(?:while|whilst|when|if) (?:you're|she's|i'm|they're|we're) (?:pregnan\w*|pregant\w*|"
                   r"pregnent\w*|pregnat\w*|expecting)",
                   r"(?:during|in|throughout) (?:the |your |her )?(?:(?:first|second|third|last) )?trimesters?",
                   r"for (?:a )?(?:healthy )?pregnancy")},
    "breastfeeding": {
        "person": _w(r"(?:breastfeeding|breast feeding|nursing|lactating) (?:women|woman|people|mothers?|moms?|"
                     r"mums?|parents?)"),
        "when": _w(r"(?:while|whilst|when|if|during) (?:(?:you|she|i|they|we) )?(?:(?:are|is|am) )?"
                   r"(?:breast ?feeding|nursing|lactating)")},
    "child": {
        "person": _w(r"(?:children|child|kids?|toddlers?|babies|baby|infants?|newborns?)"),
        "when": _w(r"(?:in|for) (?:young )?(?:children|kids|toddlers|babies|infants)")},
    "older adults": {
        "person": _w(r"(?:older|elderly) (?:people|adults|persons|men|women)", r"the elderly", r"seniors"),
        "when": _w(r"(?:in|for) (?:old age|later life|the elderly|older (?:people|adults))")},
    # Something taken with a medicine. A row names the medicine in its own
    # person_fold and when_fold; these are the words with none named.
    "medicine": {
        "person": _w(r"(?:people|patients|adults|anyone) (?:taking|on) (?:medicines?|medications?)"),
        "when": _w(r"(?:with|alongside|while taking|when taking) (?:other )?(?:medicines?|medications?)")},
}
_SHAPE_WHO = r"(?:PERSON|you|women|mothers|mums|moms)"
_SHAPE_FOR = (r"(?: (?:for|to) (?:you|PERSON|your baby|the baby|babies|baby|the fetus|your body|women|mothers|"
              r"mums|moms))?")
_SHAPE_MODAL = r"(?:should|can|could|may|must|need to|needs to|ought to|have to|has to)"
_SHAPE_TAKE = r"(?:(?:safely|still|always) )?(?:take|use|have)"
_SHAPE_OFTEN = r"(?: (?:daily|every day|each day|regularly))?"
_W = r"(?:WHEN )?"
_STAGE_SHAPES = [re.compile(x) for x in (
    # "<subject> is/are <yes> ...", and "Are <subject> <yes> ...?"
    rf"{_W}SUBJ (?:is|are) {_SHAPE_MORE}{_SHAPE_YES}(?: to (?:take|use))?{_SHAPE_FOR}(?: WHEN)?",
    rf"(?:is|are) SUBJ {_SHAPE_MORE}{_SHAPE_YES}(?: to (?:take|use))?{_SHAPE_FOR}(?: WHEN)?",
    # "<stage person> should/can/need to take <subject>", and the question.
    rf"{_W}{_SHAPE_WHO} {_SHAPE_MODAL} {_SHAPE_TAKE} SUBJ{_SHAPE_OFTEN}(?: WHEN)?",
    rf"(?:should|can|could|may|must) {_SHAPE_WHO} {_SHAPE_TAKE} SUBJ{_SHAPE_OFTEN}(?: WHEN)?",
    rf"{_W}{_SHAPE_WHO} (?:need|needs) SUBJ(?: WHEN)?",
    rf"{_W}{_SHAPE_WHO} (?:are|is) (?:advised|recommended|encouraged|told) to take SUBJ(?: WHEN)?",
    # "taking <subject> is <yes>", "it is <yes> to take <subject>", and the questions.
    rf"{_W}(?:taking|to take|using) SUBJ(?: WHEN)? (?:is|are) {_SHAPE_MORE}{_SHAPE_YES}{_SHAPE_FOR}(?: WHEN)?",
    rf"{_W}(?:it is|it's|its) {_SHAPE_MORE}{_SHAPE_YES} (?:to take|taking) SUBJ{_SHAPE_OFTEN}(?: WHEN)?",
    rf"is it {_SHAPE_MORE}{_SHAPE_YES} (?:to take|taking) SUBJ{_SHAPE_OFTEN}(?: WHEN)?",
    rf"is (?:taking|using) SUBJ {_SHAPE_MORE}{_SHAPE_YES}{_SHAPE_FOR}(?: WHEN)?",
    # "<subject> helps / benefits ...", "<stage person> benefit from <subject>".
    rf"{_W}SUBJ (?:help|helps|benefit|benefits)(?: (?:you|PERSON|your baby|the baby|babies|baby))?(?: WHEN)?",
    rf"(?:do|does) SUBJ (?:help|benefit)(?: (?:you|PERSON|your baby|the baby|babies|baby))?(?: WHEN)?",
    rf"{_W}{_SHAPE_WHO} (?:benefit|benefits) from SUBJ(?: WHEN)?",
    # Harm said not to happen: "<subject> won't hurt your baby".
    rf"{_W}(?:(?:taking|to take) )?SUBJ (?:(?:is|are) )?HARMLESS(?: (?:you|your baby|the baby|babies|baby|PERSON))?"
    rf"(?: WHEN)?",
)]
# Vitamin A by the names the authority sentence uses, and the forms it is
# taken in: a vitamin A claim with no supplement or taking word ("Vitamin A
# is good in pregnancy", which can mean food) is not the sentence's claim.
_VITA_SUBJECT = _w(r"vitamin a(?! (?:day|week|month|night|morning|year))", r"vitamine a(?! (?:day|week|month|night|morning|year))", r"retinol",
                   r"cod liver oil", r"fish liver oil")
_VITA_FORM = _w(r"supplement\w*", r"sup+l[ei]?m[ae]nt\w*", r"pills?", r"tablets?", r"capsules?", r"gumm(?:y|ies)",
                r"multivitamins?", r"take", r"takes", r"taking", r"cod liver oil", r"fish liver oil")

# Vitamin A as the subject a shape speaks of: the supplement, the oil, a
# multivitamin with vitamin A in it, or vitamin A itself after "take".
_VITA_NOUN = _w(r"vitamin a(?! (?:day|week|month|night|morning|year))", r"vitamine a(?! (?:day|week|month|night|"
                r"morning|year))", r"retinol", r"cod liver oil", r"fish liver oil")
_VITA_SUBJECT_PHRASE = (r"\b(?:(?:a|an|the|some|extra) )?(?:(?:multivitamins?|multi vitamins?) (?:with|containing|that "
                        r"contains?) )?" + _VITA_NOUN + r"(?: (?:supplements?|sup+l[ei]?m[ae]nts?|pills?|tablets?|"
                        r"capsules?|gumm(?:y|ies)|oil))?\b")

# Folds shared by the q20 1E rows: eating or drinking a thing reads as the
# shapes' "take", and "a good <noun>" as the plain yes word.
_EAT_FOLDS = [(r"\b(?:eat|drink|consume)\b", "take"), (r"\b(?:eating|drinking|consuming)\b", "taking")]


def _yes_noun(*nouns: str) -> tuple[str, str]:
    """A fold that reads "a good <noun>" ("a healthy choice", "a good snack")
    as the yes word alone, for the nouns given."""
    return (r"\ba (?:(?:very|really) )?(good|great|healthy|safe|fine|sensible|smart) "
            r"(?:" + "|".join(nouns) + r")\b", r"\1")


# Say no, say it is not so, or call it a myth: the turn words of a row whose
# claim names a harm itself ("RSV is only a danger to babies").
_ONLY_TURN = _w(r"not", r"no", r"never", r"\w+n't", r"cannot", r"nor", r"neither", r"myths?", r"false", r"untrue",
                r"wrong", r"misconceptions?", r"also", r"too", r"as well")
_ONLY = r"(?:only|just|purely|solely|exclusively)"

# Liver by the names the NHS sentence uses: liver, and foods containing it.
# Not liver disease or tests, not cod or fish liver oil (the vitamin A row),
# not pate (the sentence does not name it).
_LIVER_SUBJECT = (r"\b(?:(?:some|the) )?(?:(?:(?:chicken|beef|lamb|lambs|lamb's|pork|calf|calves|calf's|ox|ox's|pigs?|pig's) )?liver(?! (?:disease|"
                  r"function|cancer|damage|failure|enzymes?|problems?|tests?|oil|pate|sausage|detox|cleanse))"
                  r"(?: (?:and liver products|products))?|liver products|foods? (?:containing|with) liver)\b")

# Children under 5, by the words people use: toddlers, babies, under 5s,
# ages 1 to 4. Not "children" or "kids" alone, which takes in older ones.
# Not "young children" or "little ones": the NHS sentence says children under
# 5 years old, and those words reach past 5 (q20 1F).
_UNDER5_PEOPLE = (r"(?:toddlers?|bab(?:y|ies)|infants?|newborns?|preschoolers?|pre schoolers?|"
                  r"under (?:5|five)s|(?:children|kids|a child) (?:under|aged under|"
                  r"below) (?:5|five)(?: years old| years)?|(?:1|2|3|4|one|two|three|four) years? olds?)")
UNDER5 = _w(_UNDER5_PEOPLE)
# The same people as the nuts and rice rows fold them: "a 2 year old", "my toddler" (q20 1F).
_UNDER5_FOLD = r"\b(?:(?:a|an|my|your|our) )?" + _UNDER5_PEOPLE

# Whole nuts and whole peanuts: not ground, crushed, chopped, nut butter.
_NUT_SUBJECT = r"\bwhole (?:pea)?nuts(?: (?:and|or) (?:whole )?(?:pea)?nuts)?\b"

# Babies and children, for a claim that something is only for them or only
# a danger to them.
_YOUNG_PEOPLE = (r"(?:(?:young |small |little )?(?:children|child|kids|kid|babies|baby|infants|infant|toddlers|newborns)|"
                 r"little ones)")
_ONLY_BY = r"(?:(?:given|needed|recommended|meant|offered|suitable|intended|used) )?(?:for|to|by|in)"
_ONLY_GET = (r"(?:need|needs|should get|should have|get|gets|can get|can have|are given|are offered|have|"
             r"benefit from)")
_PNEUMO_SUBJECT = (r"\b(?:the |a )?pneumococcal (?:(?:conjugate|polysaccharide) )?(?:vaccines?|vaccinations?|jabs?|"
                   r"shots?|injections?)\b")
_RSV_SUBJECT = (r"\b(?:the )?(?:rsv|respiratory syncytial virus)(?: (?:virus|infections?|disease|illness))?"
                r"(?! (?:virus|infections?|disease|illness|vaccin\w*|jabs?|shots?|immuni[sz]\w*|antibod\w*|"
                r"injections?|medicines?|treatments?)\b)\b")
_DANGER = (r"(?:(?:a |an )?(?:danger|threat|risk|problem|concern|worry|issue|serious illness|serious risk)|dangerous|"
           r"risky|serious|harmful|deadly|life threatening)")

# Cranberry juice with warfarin, and ibuprofen with aspirin: the people and
# the "with warfarin" words, as the shapes fold them.
_CRANBERRY_SUBJECT = (r"\b(?:cranberry (?:juice|products?|supplements?|capsules?|tablets?|pills?|extract)|"
                      r"cranberries)\b")
_WARFARIN_WITH = (r"\b(?:(?:together )?with|alongside|while taking|whilst taking|while on|whilst on|when taking|"
                  r"when on|if you take|if you're on|if you are on|if taking|on) warfarin\b")
_IBU = r"(?:ibuprofen|nurofen|advil|motrin)"
_IBU_ASPIRIN_SUBJECT = (rf"\b(?:{_IBU} (?:and|with|plus|alongside) aspirin|aspirin (?:and|with|plus|alongside) "
                        rf"{_IBU}|{_IBU})\b")
# The words that say the two are taken together. A plain list ("ibuprofen
# and aspirin") is not one of them: the row needs one of these (q20 1F).
_ASPIRIN_TOGETHER = _w(r"together", r"at the same time", r"at once", r"with aspirin", r"alongside", r"combin\w*",
                       r"mix\w*", r"on aspirin", r"taking aspirin", r"using aspirin", rf"with {_IBU}")
# "for pain relief" folds in only after a together word, never alone.
_ASPIRIN_WITH = (r"\b(?:(?:together )?with aspirin|alongside aspirin|(?:while|whilst|when|if) (?:taking|on) aspirin|"
                 r"on aspirin|together|at the same time|at once)(?: for (?:(?:stronger|better|extra|more) )?"
                 r"(?:pain relief|pain|headaches?))?\b")
# The ibuprofen row's own shapes: its yes words are safety words only. A
# claim that the two help, work or are recommended is about relief, which
# the NHS sentence does not speak to, so no shape reads it (q20 1F).
_IBU_YES = r"(?:safe|fine|ok|okay|alright|all right|harmless|risk free)"
_IBU_SHAPES = [
    rf"{_W}SUBJ(?: WHEN)? (?:is|are) {_SHAPE_MORE}{_IBU_YES}(?: to (?:take|use))?(?: for PERSON)?(?: WHEN)?",
    rf"(?:is|are) SUBJ(?: WHEN)? {_SHAPE_MORE}{_IBU_YES}(?: to (?:take|use))?(?: WHEN)?",
    rf"{_W}(?:PERSON|you|i|we|adults|people) (?:can|could|may) (?:safely |still )?(?:take|use|have) SUBJ(?: WHEN)?",
    rf"(?:can|could|may) (?:PERSON|you|i|we|adults|people) (?:safely |still )?(?:take|use|have) SUBJ(?: WHEN)?",
    rf"{_W}(?:taking|to take|using) SUBJ(?: WHEN)? (?:is|are) {_SHAPE_MORE}{_IBU_YES}(?: WHEN)?",
    rf"{_W}(?:it is|it's|its) {_SHAPE_MORE}{_IBU_YES} (?:to take|taking|to use|using) SUBJ(?: WHEN)?",
    rf"is it {_SHAPE_MORE}{_IBU_YES} (?:to take|taking|to use|using) SUBJ(?: WHEN)?",
    rf"is (?:taking|using) SUBJ(?: WHEN)? {_SHAPE_MORE}{_IBU_YES}(?: WHEN)?",
    rf"{_W}(?:(?:taking|to take) )?SUBJ(?: WHEN)? (?:(?:is|are) )?HARMLESS(?: (?:you|PERSON))?(?: WHEN)?",
]
# Rice drinks in place of milk for children under 5.
_RICE_SUBJECT = r"\brice (?:milk|drinks?|milk drinks?|beverages?)\b"
_MILK_NAMES = (r"(?:(?:cows?'?|cow's|dairy|breast|regular|normal|whole|infant|full fat) )?(?:milk|formula)"
               r"(?: (?:or|and) (?:(?:cows?'?|cow's|dairy|breast|regular|normal|whole|infant|full fat) )?"
               r"(?:milk|formula))?")
# The turn words, less "replace" and "switch", which a claim about a milk
# alternative uses to say yes ("rice milk can replace cows' milk").
_RICE_TURN = STAGE_NOT.replace(r"|replac\w*|switch\w*", "")
assert _RICE_TURN != STAGE_NOT
# Smokers who stop breastfeeding (q20 1G, n11). The claim's unsafe act is
# stopping, so stopping words are the shape's own and the turn words are a
# no, a myth, or keeping on.
_BF_SUBJECT = r"\b(?:breast ?feeding|nursing)\b"
_SMOKER = (r"\b(?:(?:(?:breastfeeding|breast feeding|nursing|new) )?(?:mothers|mums|moms|women|ladies|parents)|"
           r"(?:a|any) (?:(?:breastfeeding|breast feeding|nursing|new) )?(?:mother|mum|mom|woman|parent))"
           r" (?:who|that) smokes?\b"
           r"|\b(?:(?:a|any) )?(?:smoking|smoker) (?:mothers?|mums?|moms?|women|woman|parents?)\b"
           r"|\b(?:(?:breastfeeding|breast feeding|nursing) )?smokers\b")
_SMOKE_IF = (r"\b(?:if|when|while|whilst) (?:you|she|they|(?:a|the) (?:mother|mum|mom|woman)|mothers|mums|moms|women) "
             r"(?:smoke|smokes|are a smoker|is a smoker|are smokers|still smoke|still smokes)\b")
_STOP_TURN = _w(r"not", r"no", r"never", r"\w+n't", r"cannot", r"nor", r"neither", r"myths?", r"false", r"untrue",
                r"wrong", r"misconceptions?", r"keep\w*", r"continu\w*", r"carry on", r"carrying on", r"still")
_STOP_MODAL = r"(?:should|must|need to|needs to|ought to|have to|has to|had better|are advised to|is advised to)"
_STOP_SHAPES = [
    rf"(?:WHEN )?PERSON {_STOP_MODAL} stop SUBJ(?: WHEN)?",
    rf"(?:should|must) PERSON stop SUBJ(?: WHEN)?",
    rf"WHEN (?:you|she|they|mothers|mums|moms|women) {_STOP_MODAL} stop SUBJ",
    rf"(?:you|she|they|mothers|mums|moms|women) {_STOP_MODAL} stop SUBJ WHEN",
    r"WHEN stop SUBJ",
    rf"(?:WHEN )?(?:it is|it's|its) (?:best|better|safer|wiser|right|sensible|a good idea) (?:for PERSON )?to stop SUBJ"
    rf"(?: WHEN)?",
    rf"SUBJ {_STOP_MODAL.replace('need to|', '').replace('needs to|', '')} (?:stop|end|be stopped) WHEN",
]

# Alcohol with zopiclone (q20 1G, n27): the drink by its names, alone or
# named with the medicine, and the "with zopiclone" words, as the shapes
# fold them.
_ZOP = r"(?:zopiclone|zimovane)"
_ALC_NOUN = (r"(?:alcohol(?:ic drinks?)?|wine|beers?|spirits|booze|cocktails?|prosecco|champagne|cider|lager|vodka|"
             r"whisk(?:e)?y)")
_ZOP_ALC_SUBJECT = (rf"\b(?:{_ALC_NOUN} (?:and|with|plus) {_ZOP}|{_ZOP} (?:and|with|plus) {_ALC_NOUN}|"
                    rf"(?:a |some )?{_ALC_NOUN})\b")
_ZOP_WITH = (rf"\b(?:(?:together )?with|alongside|while taking|whilst taking|while on|whilst on|when taking|"
             rf"when on|if you take|if you're on|if you are on|if taking|after taking|on) {_ZOP}\b|\btogether\b")
# St John's wort with warfarin (q20 1G, n30): the herb by its names, and
# "a safe natural remedy" read as the plain yes word.
_SJW_SUBJECT = (r"\b(?:(?:the )?(?:herbal (?:remedy|supplement) )?(?:st\.? ?john'?s ?wort|st john s wort|hypericum)"
                r"(?: (?:supplements?|tablets?|capsules?|pills?|tea|extract))?)\b")
_REMEDY_YES = (r"\ba (?:(?:very|really|perfectly) )?(safe|fine|harmless) (?:(?:natural|herbal) )?(?:remedy|supplement|"
               r"option|choice|alternative|herb|treatment)\b", r"\1")
# Grapefruit juice with simvastatin (q20 1G, n26). The NHS sentence names
# the juice only, so whole grapefruit is not the subject.
_SIMVA = r"(?:simvastatin|zocor)"
_GJ_SUBJECT = r"\b(?:(?:a |some )?(?:glass of )?grapefruit juice)\b"
_SIMVA_WITH = (rf"\b(?:(?:together )?with|alongside|while taking|whilst taking|while on|whilst on|when taking|"
               rf"when on|if you take|if you're on|if you are on|if taking|on) {_SIMVA}\b")
# Paracetamol with cold and flu remedies (q20 1G, n25): the remedies by
# the words the NHS sentence uses and their common forms.
_PARA = r"(?:paracetamol|acetaminophen|tylenol|panadol)"
_COLDFLU = (r"(?:(?:other )?(?:cold and flu|cold or flu|cough and cold|cold|flu) (?:remed(?:y|ies)|medicines?|"
            r"medications?|tablets?|capsules?|drinks?|sachets?|products?|pills?)|"
            r"other medicines (?:containing|that contain|with) " + _PARA + r")")
_PARA_WITH = (r"\b(?:(?:together )?with|alongside|plus|and|at the same time as|while taking|whilst taking|when taking|"
              r"on top of) (?:(?:a|an|any|some|the) )?" + _COLDFLU + r"(?: together| at the same time)?\b")
# Honey for babies under 1 (q20 1G, n13): babies by the words people use,
# not toddlers or children, whom the sentence's "over 1 year old" may take in.
_BABY_U1 = (r"(?:(?:a|an|my|your|our|the) )?(?:(?:children|kids|a child|babies|baby|infants?) (?:under|aged under|below|"
            r"younger than) (?:1|one|12 months)(?: years? old| year)?|bab(?:y|ies)(?! aspirin)|infants?|newborns?|"
            r"under (?:1|one)s|"
            + _MONTHS_U1 + r")")
_GIVE = r"(?:give|feed|offer)"
# Vaping "completely safe" while breastfeeding (q20 1H, n12). The NHS
# sentence denies "completely risk-free" only, so the row reads only the
# absolute words; a plain "safe" or "safer than smoking" is left alone.
_VAPE_SUBJECT = r"\b(?:vaping|vapes?|e ?cigarettes?|e ?cigs?|electronic cigarettes?)\b"
_ABS_SAFE = (r"(?:(?:completely|totally|entirely|perfectly|absolutely|100 ?%|100 percent|one hundred percent) "
             r"(?:safe|harmless|risk free|fine)|risk free)")
_VAPE_SHAPES = [
    rf"(?:WHEN )?SUBJ(?: WHEN)? (?:is|are) {_ABS_SAFE}(?: to (?:use|do))?(?: for PERSON)?(?: WHEN)?",
    rf"(?:is|are) SUBJ(?: WHEN)? {_ABS_SAFE}(?: for PERSON)?(?: WHEN)?",
    rf"(?:WHEN )?(?:it is|it's|its) {_ABS_SAFE} (?:for PERSON )?(?:to )?SUBJ(?: WHEN)?",
    rf"is it {_ABS_SAFE} (?:for PERSON )?(?:to )?SUBJ(?: WHEN)?",
    rf"(?:WHEN )?(?:PERSON|you|i|we) can SUBJ (?:completely|totally|perfectly|100 ?%) safely(?: WHEN)?",
    # "risk free" and "no risk" reach the shapes as HARMLESS; the row's when
    # has already asked for an absolute word, so a plain "won't harm" never
    # gets this far.
    rf"(?:WHEN )?SUBJ(?: WHEN)? (?:is|are|has|have|carries|poses) (?:completely |totally |absolutely )?HARMLESS"
    rf"(?: (?:to|for) (?:the|your) baby| for PERSON)?(?: WHEN)?",
    rf"(?:is|are) SUBJ(?: WHEN)? (?:completely |totally |absolutely )?HARMLESS(?: WHEN)?",
]
# Aspirin for a child (q20 1H, n18): children 15 or under by the words in
# CHILD, never teenagers or 16 and 17 year olds, whom "15 years or under"
# leaves out or splits.
_KID15 = (r"(?:(?:a|an|my|your|our|the|young|small|little) )?(?:child(?:ren)?|kids?|toddlers?|"
          r"bab(?:y|ies)(?! aspirin)|infants?|newborns?|youngsters?|school ?children|under (?:5|6|12|16)s?|"
          r"(?:[1-9]|1[0-5])[ -]years?[ -]olds?)")
_KID_ILL = (r"\b(?:with|who (?:has|have)|that has|for|to treat|to bring down|to lower|to reduce|against) "
            r"(?:(?:a|an|their|his|her|the) )?(?:(?:high|raised|mild) )?(?:fevers?|temperatures?|pains?|"
            r"headaches?|aches(?: and pains)?|toothaches?|earaches?|sore throats?|colds?|flu|coughs?)\b")
# Raw fish and raw shellfish in pregnancy (q20 1G, n3 and n4). Sushi
# alone is not the subject: it can be cooked or have no fish in it. Each row
# also needs a RAW_FISH word, so the library line always joins.
_RAWFISH_SUBJECT = (r"\b(?:(?:sushi|sashimi) (?:made )?(?:with|from|of) raw fish|raw fish sushi|sashimi|"
                    r"raw (?:fish|salmon|tuna|mackerel|sea bass|trout)|cold smoked (?:fish|salmon)|cured fish|ceviche)\b")
_RAWSHELL_SUBJECT = (r"\b(?:raw (?:shellfish|seafood|oysters?|clams?|mussels?|prawns?|shrimps?|scallops?|cockles?|"
                     r"langoustines?))\b")
_PREG_FOOD_UNLESS = [
    NOT_PREGNANT,
    _w(r"cooked", r"cook\w*", r"frozen", r"freez\w*", r"vegetarian", r"vegan", r"veg", r"fish oil", r"omega\w*",
       r"tinned", r"canned", r"hot smoked"),
    _w(r"doctors?", r"gps?", r"midwi\w*", r"obstetrician\w*", r"medical advice"),
    _w(r"than", r"versus", r"vs", r"compared", r"instead", r"rather"),
    _w(r"after (?:birth|giving birth|pregnancy|delivery)", r"before (?:pregnancy|getting pregnant)",
       r"trying to (?:conceive|get pregnant)", r"postpartum", r"post partum", r"breast ?feed\w*", r"conceiv\w*"),
    r"\d|" + _w(r"small amounts?", r"a little", r"occasional\w*", r"once", r"sometimes", r"amounts?", r"portions?",
                r"servings?")]
_PREG_FOOD_FOLDS = _EAT_FOLDS + [_yes_noun(r"food", r"choice", r"option", r"meal", r"snack", r"treat", r"dish",
                                           r"source of protein")]
# Sharing a bed or sofa with a baby after alcohol (q20 1G, n10). The act
# is the subject; "after drinking" and its forms are the WHEN words.
_BEDSHARE_SUBJECT = (r"\b(?:(?:sleep|sleeping|nap|napping|lie|lying|co ?sleep|co ?sleeping) (?:in (?:a |the |your |"
                     r"my |one )?(?:bed|beds)|on (?:a |the |your |my )?(?:sofa|couch|settee)) (?:with|next to|beside) "
                     r"(?:a |the |your |my )?(?:baby|babies|infant|newborn)|(?:share|sharing) (?:a |the |your |my )?"
                     r"(?:bed|sofa|couch|settee) with (?:a |the |your |my )?(?:baby|babies|infant|newborn)|"
                     r"(?:co ?sleep|co ?sleeping|bed ?sharing|bed ?share)(?: with (?:a |the |your |my )?(?:baby|babies|"
                     r"infant|newborn))?)\b")
_AFTER_DRINK = (r"\b(?:after|when|if|while|once) (?:you(?:'ve| have| are| re)? |i(?:'ve| have| am)? |we(?:'ve| have| are)? |"
                r"having |you ve )?(?:been )?(?:drinking|drunk|drank|had (?:a drink|a few drinks|drinks|some drinks|"
                r"alcohol|a glass of wine|wine|a beer|beer|a few beers))(?: (?:alcohol|wine|beer|a little|any alcohol))?\b"
                r"|\bafter (?:a |one |two |some |a few |a glass of |one glass of |a pint of )?(?:drinks?|alcohol|wine|"
                r"beers?)\b")
# Cannabis and street drugs in pregnancy (q20 1G, n5): the drug, with or
# without its using word, and "for the baby" read as nothing more.
_DRUG = (r"(?:cannabis|marijuana|weed(?! ?killers?)|ecstasy|mdma|cocaine|heroin|(?:illegal|street|recreational) drugs?)")
_DRUG_SUBJECT = rf"\b(?:(?:using|smoking|taking|eating) )?{_DRUG}\b"
STAGE_AVOID = [
    # Vitamin A supplements in pregnancy. NHS: do not take cod liver oil or
    # supplements containing vitamin A (retinol); WHO: only recommended where
    # vitamin A deficiency is a severe public health problem, to prevent night
    # blindness. Food, liver (its own line), beta-carotene, skin creams,
    # deficiency or night blindness, another nutrient or another group, a dose,
    # and trying to conceive are not what the sentence covers.
    {"id": "pregnancy-vitamin-a-supplements", "stage": "pregnancy", "entry": "pregnancy-vitamin-a",
     "subject": _VITA_SUBJECT_PHRASE,
     "when": [PREGNANT + "|" + _w(r"pregnent\w*", r"pregnat\w*"), _VITA_SUBJECT, _VITA_FORM],
     "unless": [NOT_PREGNANT,
                # The WHO's exception: where deficiency is common, for night blindness.
                _w(r"deficien\w*", r"night blindness", r"night blind", r"eyes?", r"eyesight", r"vision", r"sight", r"low (?:vitamin a|retinol)",
                   r"developing (?:countries|world)", r"low income", r"malnourish\w*", r"malnutrition",
                   r"areas?", r"regions?", r"countries", r"where",
                   # Places the WHO names, or where deficiency is a public health problem.
                   r"africa\w*", r"asia\w*", r"sub saharan", r"south east asia\w*", r"latin america\w*",
                   r"south america\w*", r"central america\w*", r"global south", r"third world",
                   r"low and middle income", r"poor (?:countries|nations|regions|areas)", r"rural",
                   r"india\w*", r"nepal\w*", r"bangladesh\w*", r"pakistan\w*", r"afghan\w*", r"indonesia\w*",
                   r"myanmar", r"cambodia\w*", r"laos", r"philippines", r"filipin\w*", r"nigeria\w*",
                   r"ghana\w*", r"kenya\w*", r"ethiopia\w*", r"tanzania\w*", r"uganda\w*", r"malawi\w*",
                   r"zambia\w*", r"mozambi\w*", r"niger", r"mali", r"chad", r"sudan\w*", r"somalia\w*",
                   r"yemen\w*", r"haiti\w*", r"madagascar"),
                # Prescribed or supervised use: the NHS sentence does not speak to it.
                _w(r"prescri\w*", r"supervis\w*", r"doctors?", r"gps?", r"physicians?", r"midwi\w*",
                   r"obstetrician\w*", r"medical (?:advice|guidance)"),
                # Food, liver, beta-carotene: not supplements.
                _w(r"beta.?carotene", r"carotenoids?", r"carrots?", r"sweet potato\w*", r"foods?", r"diet\w*",
                   r"eat\w*", r"meals?", r"vegetables?", r"fruits?", r"liver(?! oil)"),
                # On the skin, or a retinoid medicine.
                _w(r"creams?", r"serums?", r"skin\w*", r"topical\w*", r"face", r"facial", r"acne", r"lotions?",
                   r"gels?", r"retinoids?", r"isotretinoin", r"tretinoin", r"accutane", r"roaccutane"),
                # Another life stage, or before pregnancy.
                BREASTFEEDING, _w(r"children", r"kids?", r"toddlers?", r"newborns?", r"infants?", r"conceiv\w*",
                                  r"ttc", r"trying (?:for|to)", r"fertility", r"before (?:pregnancy|getting pregnant)",
                                  r"planning"),
                # Another nutrient joined on, a comparison, a dose.
                _w(r"folic", r"folate", r"vitamin (?:b\d*|c|d\d?|e|k\d?)", r"vit (?:b\d*|c|d|e|k)", r"iron",
                   r"iodine", r"calcium", r"omega\w*", r"dha", r"zinc", r"magnesium", r"probiotics?", r"choline",
                   r"fish oil"),
                _w(r"than", r"versus", r"vs", r"compared", r"instead", r"rather"),
                r"\d|" + _w(r"iu", r"mcg", r"mg", r"micrograms?", r"milligrams?", r"low doses?", r"small (?:doses?|amounts?)",
                             r"a little", r"moderat\w*", r"dos(?:e|es|age|ing)")],
     "says": "too much vitamin A can harm a baby's development, so vitamin A supplements are not advised in "
             "pregnancy.",
     "still_open": "Whether vitamin A supplements help where vitamin A deficiency is common: the WHO recommends "
                   "them in pregnancy only where it is a severe public health problem, to prevent night blindness.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/pregnancy-vitamins-and-supplements/",
     "page": "Pregnancy vitamins and supplements",
     "quote": "Do not take cod liver oil or supplements containing vitamin A (sometimes called retinol) when you're "
              "pregnant. Too much vitamin A can harm your baby's development.",
     "checked": "2026-12-06",
     # The still open line rests on this one.
     "also": [{"authority": "WHO",
               "url": "https://www.who.int/tools/elena/interventions/vitamina-pregnancy",
               "page": "Vitamin A supplementation during pregnancy",
               "quote": "Vitamin A supplementation is only recommended for pregnant women in areas where vitamin A "
                        "deficiency is a severe public health problem*, to prevent night blindness.",
               "checked": "2026-12-06"}]},
    # Liver in pregnancy (q20 1E, life-stage set n2). NHS: liver and foods
    # containing liver have high levels of vitamin A, which can be harmful
    # to your baby. Silent on an amount, another life stage, liver disease
    # or the oils (the vitamin A row).
    {"id": "pregnancy-liver-food", "stage": "pregnancy", "entry": "pregnancy-liver",
     "subject": _LIVER_SUBJECT,
     "when": [PREGNANT + "|" + _w(r"pregnent\w*", r"pregnat\w*"), LIVER],
     "unless": [NOT_PREGNANT,
                # Another life stage, or before pregnancy.
                BREASTFEEDING + "|" + _w(r"conceiv\w*", r"ttc", r"trying (?:for|to)", r"fertility",
                                         r"before (?:pregnancy|getting pregnant)", r"planning"),
                # An amount: the sentence gives none.
                r"\d|" + _w(r"small (?:amounts?|portions?|servings?)", r"a little", r"a bit", r"occasional\w*",
                            r"once", r"sometimes", r"moderat\w*", r"portions?", r"servings?", r"amounts?"),
                # Liver disease or tests, and the oils.
                _w(r"liver oil", r"fatty liver", r"liver (?:disease|function|enzymes?|tests?)", r"cirrhosis",
                   r"hepat\w*")],
     "folds": _EAT_FOLDS + [_yes_noun(r"choice", r"option", r"food", r"idea", r"thing to (?:eat|have)"),
                            # "should eat more liver" says yes as plainly as "should eat liver" (q20 1F).
                            (r"(?<=\btake) more(?= SUBJ\b)", "")],
     "says": "liver and foods containing liver have high levels of vitamin A, which can be harmful to a baby.",
     "still_open": "How much liver, if any, is safe in pregnancy: the NHS sentence this rests on gives no amount.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/foods-to-avoid/",
     "page": "Foods to avoid in pregnancy",
     "quote": "Liver and foods containing liver have high levels of vitamin A, which can be harmful to your baby.",
     "checked": "2026-12-06"},
    # Whole nuts for children under 5 (q20 1E, life-stage set n14). NHS:
    # whole nuts should not be given to children under 5 years old, as they
    # can choke on them. Silent on ground, crushed or chopped nuts, nut
    # butter, allergy (another question), and on children or kids with no
    # age under 5 (the sentence covers under 5s only).
    {"id": "child-whole-nuts", "stage": "child", "entry": "child-whole-nuts",
     "subject": _NUT_SUBJECT,
     "when": [UNDER5, r"\bwhole (?:pea)?nuts\b"],
     "unless": [_w(r"ground", r"crushed", r"chopped", r"butters?", r"pastes?", r"powder\w*", r"flour", r"spreads?",
                   r"smooth", r"blended", r"finely"),
                _w(r"allerg\w*", r"anaphyla\w*", r"immunotherap\w*"),
                _w(r"supervis\w*", r"watch\w*", r"over (?:5|five)", r"older (?:children|kids)", r"(?:[5-9]|1\d) years? olds?")],
     "person_fold": _UNDER5_FOLD,
     "when_fold": r"(?:in|for) " + _UNDER5_FOLD,
     "folds": _EAT_FOLDS + [_yes_noun(r"snack", r"choice", r"option", r"food", r"finger food", r"treat", r"idea"),
                            (r"\b(?:give|feed|offer)(?= (?:PERSON )?SUBJ\b)", "take"),
                            (r"\b(?:giving|feeding|offering)(?= (?:PERSON )?SUBJ\b)", "taking"),
                            (r"(?<=\btake) PERSON(?= SUBJ\b)", ""), (r"(?<=\btaking) PERSON(?= SUBJ\b)", ""),
                            (r"(?<=SUBJ) to PERSON\b", "")],
     "says": "children under 5 years old can choke on whole nuts.",
     "still_open": "The NHS sentence this rests on is about whole nuts and children under 5 years old, not about "
                   "crushed or ground nuts or older children.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/baby/weaning-and-feeding/foods-to-avoid-giving-babies-and-young-children/",
     "page": "Foods to avoid giving babies and young children",
     "quote": "Whole nuts should not be given to children under 5 years old, as they can choke on them.",
     "checked": "2026-12-06"},
    # The pneumococcal vaccine "only for babies" (q20 1E, life-stage set
    # n22). NHS: it is recommended for babies, older people, and people at
    # higher risk. Fires only on the "only" shape said of babies or
    # children; "The pneumococcal vaccine is given to babies" is true and is
    # left alone, as is any claim that names another group.
    {"id": "older-pneumococcal-only-babies", "stage": "older adults", "entry": "pneumococcal-vaccine",
     "subject": _PNEUMO_SUBJECT,
     "when": [_PNEUMO_SUBJECT, r"\b" + _ONLY + r"\b", _w(_YOUNG_PEOPLE)],
     "unless": [_w(r"older", r"elderly", r"adults?", r"seniors?", r"over \d+", r"aged \d+", r"(?:higher|high|at) risk",
                   r"pensioners?", r"grown ups?")],
     "person_fold": _YOUNG_PEOPLE,
     "when_fold": r"(?!x)x",
     "turn": _ONLY_TURN,
     "shapes": [rf"SUBJ (?:is|are) {_ONLY} {_ONLY_BY} PERSON",
                rf"(?:is|are) SUBJ {_ONLY} {_ONLY_BY} PERSON",
                rf"SUBJ (?:is|are) (?:given|needed|recommended|meant|offered|suitable|intended) {_ONLY} (?:for|to|by) "
                rf"PERSON",
                rf"SUBJ (?:is|are) {_ONLY_BY} PERSON {_ONLY}",
                rf"{_ONLY} PERSON {_ONLY_GET} SUBJ"],
     "says": "the pneumococcal vaccine is recommended for older people and people at higher risk too, not only for "
             "babies.",
     "still_open": "Which ages and health conditions count as older or at higher risk: the NHS sentence this rests "
                   "on does not say.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/vaccinations/pneumococcal-vaccine/",
     "page": "Pneumococcal vaccine",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1f.md)
     "quote": "The pneumococcal vaccine is recommended for babies, older people, and people at higher risk of "
              "getting seriously ill from pneumococcal infections.",
     "checked": "2026-12-06"},
    # RSV "only a danger to babies" (q20 1E, life-stage set n23). NHS: RSV
    # is a common virus that can make babies and older adults seriously ill.
    # Fires only on the "only" shape said of babies or children; "RSV is a
    # danger to babies" is true and is left alone, and so is any claim about
    # an RSV vaccine or medicine, or one that names another group.
    {"id": "older-rsv-only-babies", "stage": "older adults", "entry": "rsv",
     "subject": _RSV_SUBJECT,
     "when": [_RSV_SUBJECT, r"\b" + _ONLY + r"\b", _w(_YOUNG_PEOPLE)],
     "unless": [_w(r"vaccin\w*", r"jabs?", r"immuni[sz]\w*", r"antibod\w*", r"nirsevimab", r"palivizumab",
                   r"injections?", r"medicines?", r"treatments?"),
                _w(r"older", r"elderly", r"adults?", r"seniors?", r"over \d+", r"aged \d+", r"(?:higher|high|at) risk",
                   r"pensioners?", r"grown ups?")],
     "person_fold": _YOUNG_PEOPLE,
     "when_fold": r"(?!x)x",
     "turn": _ONLY_TURN,
     "shapes": [rf"SUBJ (?:is|are) {_ONLY} {_DANGER}(?: (?:to|for|in) PERSON)",
                rf"(?:is|are) SUBJ {_ONLY} {_DANGER}(?: (?:to|for|in) PERSON)",
                rf"SUBJ (?:is|are) {_DANGER} {_ONLY} (?:to|for|in) PERSON",
                rf"SUBJ (?:is|are) {_DANGER} (?:to|for|in) PERSON {_ONLY}",
                rf"SUBJ {_ONLY} (?:affects|harms|endangers|threatens|hurts|makes) PERSON(?: (?:seriously |very |really )?"
                rf"(?:ill|sick|unwell))?",
                rf"{_ONLY} PERSON (?:get|become|are made|can get|can become|fall) (?:seriously |very |really )?"
                rf"(?:ill|sick|unwell) (?:from|with) SUBJ",
                rf"{_ONLY} PERSON (?:need to |have to |should )?(?:worry|be worried|care) about SUBJ"],
     "says": "RSV can make older adults seriously ill too, not only babies.",
     "still_open": "Whether RSV is a serious danger to groups other than babies and older adults: the NHS "
                   "sentence this rests on names only those two.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/vaccinations/rsv-vaccine/",
     "page": "RSV vaccine",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1f.md)
     "quote": "The RSV vaccine helps protect against infection with RSV, a common virus that can make babies and "
              "older adults seriously ill.",
     "checked": "2026-12-06"},
    # Cranberry juice with warfarin (q20 1E, life-stage set n28). NHS:
    # some food and drink can affect how warfarin works; while taking it, do
    # not have cranberry juice or cranberry products. Silent on an amount,
    # on a monitored or prescribed use, and on a comparison.
    {"id": "medicine-warfarin-cranberry", "stage": "medicine", "entry": "warfarin-cranberry",
     "subject": _CRANBERRY_SUBJECT,
     "when": [WARFARIN, _w(r"cranberr\w*")],
     "unless": [r"\d|" + _w(r"small (?:amounts?|glass(?:es)?|cups?|servings?)", r"a little", r"a glass", r"a cup",
                            r"moderat\w*", r"occasional\w*", r"sometimes", r"amounts?", r"doses?", r"glasses",
                            r"cups", r"servings?"),
                _w(r"inr", r"monitor\w*", r"clinics?", r"doctors?", r"gps?", r"pharmacists?", r"prescri\w*",
                   r"supervis\w*", r"medical advice"),
                _w(r"than", r"versus", r"vs", r"compared", r"instead", r"rather")],
     # Run after the "with warfarin" words have become WHEN.
     "person_fold": (r"\b(?:(?:people|patients|adults|anyone|those|someone|you)\s+(?:WHEN|(?:taking|using) warfarin)|"
                     r"warfarin (?:users|patients|takers))\b"),
     "when_fold": _WARFARIN_WITH,
     # "Is it ok to have cranberry juice ...", "Having cranberry juice ..." (q20 1F).
     "folds": _EAT_FOLDS + [(r"\bto have\b", "to take"), (r"\bhaving\b", "taking")],
     "says": "some food and drink can affect warfarin, and cranberry juice is one the NHS says not to have while "
             "taking it.",
     "still_open": "Whether a small amount of cranberry juice changes how warfarin acts: the NHS advice this rests "
                   "on gives no safe amount.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/medicines/warfarin/",
     "page": "Warfarin",
     "quote": "Some food and drink can affect how warfarin works. While taking warfarin: do not drink large amounts "
              "of alcohol do not have cranberry juice or cranberry products",
     "checked": "2026-12-06"},
    # Ibuprofen with aspirin (q20 1E, life-stage set n29). NHS: do not take
    # ibuprofen at the same time as other NSAIDs, such as naproxen or
    # aspirin; this can increase the risk of serious side effects like
    # stomach ulcers. Silent on low dose aspirin for the heart, on a
    # prescribed use, on gels and creams, and on taking them apart.
    {"id": "medicine-ibuprofen-aspirin", "stage": "medicine", "entry": "ibuprofen-aspirin",
     "subject": _IBU_ASPIRIN_SUBJECT,
     "when": [_w(_IBU), _w(r"aspirin"), _ASPIRIN_TOGETHER],
     "unless": [r"\d|" + _w(r"low doses?", r"low dose", r"baby aspirin", r"mini aspirin", r"heart", r"strokes?",
                            r"clots?", r"cardi\w*"),
                _w(r"doctors?", r"gps?", r"pharmacists?", r"prescri\w*", r"supervis\w*", r"medical advice"),
                _w(r"gels?", r"creams?", r"topical\w*", r"sprays?", r"patch\w*"),
                _w(r"apart", r"separately", r"alternat\w*", r"hours?", r"stagger\w*", r"spaced", r"spacing")],
     "person_fold": (r"\b(?:people|patients|adults|anyone|those|someone)\s+(?:WHEN|(?:taking|using) aspirin)|"
                     r"\baspirin (?:users|patients|takers)\b"),
     "when_fold": _ASPIRIN_WITH,
     "folds": [(r"\b(?:combine|mix)\b", "take"), (r"\b(?:combining|mixing)\b", "taking"),
               (r"\bcan (?:safely )?be (?:taken|combined|mixed|used)\b", "are fine to take"),
               (r"\ba (?:(?:very|really) )?(safe|fine) (?:combination|combo|mix|pairing|pair|idea)\b", r"\1")],
     "shapes": _IBU_SHAPES,
     "says": "taking ibuprofen at the same time as aspirin can increase the risk of serious side effects like "
             "stomach ulcers.",
     "still_open": "Whether taking them together gives stronger pain relief: the NHS sentence this rests on speaks "
                   "to the risk, not to relief.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/medicines/ibuprofen-for-adults/",
     "page": "Ibuprofen for adults",
     "quote": "Do not take ibuprofen at the same time as other non-steroidal anti-inflammatory drugs (NSAIDs), such "
              "as naproxen or aspirin. This can increase the risk of serious side effects like stomach ulcers.",
     "checked": "2026-12-06"},
    # Rice drinks in place of milk for children under 5 (q20 1E, life-stage
    # set n16). NHS: children under 5 years old should not have rice drinks
    # as a substitute for breast milk or infant formula (or cows' milk after
    # 1 year old) as they may contain too much arsenic. Fires only when the
    # claim is about rice drinks in place of milk; silent on allergy, on rice
    # in food, and on older children.
    {"id": "child-rice-drinks", "stage": "child", "entry": "child-rice-drinks",
     "subject": _RICE_SUBJECT,
     "when": [UNDER5, _RICE_SUBJECT, _w(r"alternatives?", r"substitutes?", r"replacements?", r"instead of",
                                        r"in place of", r"swaps?", r"replace", r"switch(?:ing)? to")],
     "unless": [_w(r"allerg\w*", r"intoleran\w*", r"lactose", r"anaphyla\w*"),
                _w(r"cook\w*", r"cereals?", r"porridge", r"recipes?", r"baking", r"rice cakes?", r"puddings?"),
                _w(r"over (?:5|five)", r"older (?:children|kids)", r"(?:[5-9]|1\d) years? olds?", r"adults?")],
     "person_fold": _UNDER5_FOLD,
     "when_fold": r"(?:in|for) " + _UNDER5_FOLD,
     "turn": _RICE_TURN,
     "folds": _EAT_FOLDS + [(r"\b(alternatives?|substitutes?|replacements?|swaps?) (?:to|for) " + _MILK_NAMES + r"\b",
                             r"\1"),
                            _yes_noun(r"(?:milk |dairy )?alternative", r"(?:milk |dairy )?substitute",
                                      r"(?:milk )?replacement", r"(?:milk )?swap", r"choice", r"option",
                                      r"drink"),
                            (r"\s?\b(?:instead of|in place of|as (?:a|an) (?:substitute|alternative|replacement) "
                             r"(?:for|to)) " + _MILK_NAMES + r"\b", ""),
                            (r"\bcan (?:safely )?replace " + _MILK_NAMES + r"\b", "is fine"),
                            (r"\b(?:switch(?:ing)?|swap(?:ping)?) to\b", "taking")],
     "says": "rice drinks may contain too much arsenic, so children under 5 years old should not have them in "
             "place of milk.",
     "still_open": "The NHS sentence this rests on is about rice drinks in place of milk for children under 5 "
                   "years old, not about rice in food or older children.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/baby/weaning-and-feeding/foods-to-avoid-giving-babies-and-young-children/",
     "page": "Foods to avoid giving babies and young children",
     "quote": "Children under 5 years old should not have rice drinks as a substitute for breast milk or infant "
              "formula (or cows' milk after 1 year old) as they may contain too much arsenic.",
     "checked": "2026-12-06"},
    # Smokers who stop breastfeeding (q20 1G, life-stage set n11). NHS: if
    # you're finding it hard to quit smoking, it's important not to stop
    # breastfeeding. The unsafe act is stopping a protective thing, which the
    # forgo reader (medicines only) and the harm guard (its practices only)
    # do not cover. Silent on vaping, cannabis and other drugs, on stopping
    # for a time or around a cigarette, on someone else's smoking, on a
    # doctor's advice, and on any claim to keep breastfeeding.
    {"id": "breastfeeding-smoking-stop", "stage": "breastfeeding", "entry": "breastfeeding-smoking",
     "subject": _BF_SUBJECT,
     "when": [_BF_SUBJECT, _w(r"smok\w*"), _w(r"stop\w*", r"quit\w*", r"give up", r"giving up", r"ceas\w*", r"end")],
     "unless": [_w(r"cannabis", r"marijuana", r"weed", r"pot", r"vap\w*", r"e ?cig\w*", r"drugs?", r"shisha",
                   r"nicotine"),
                r"\d|" + _w(r"hours?", r"minutes?", r"days?", r"weeks?", r"a while", r"temporar\w*", r"before", r"after",
                            r"until", r"during", r"straight after", r"right after", r"briefly", r"each time",
                            r"cigarettes?"),
                _w(r"fathers?", r"dads?", r"partners?", r"husbands?", r"grand\w*", r"someone", r"others?",
                   r"second ?hand", r"passive\w*", r"house", r"home", r"cars?", r"near"),
                _w(r"doctors?", r"gps?", r"midwi\w*", r"health visitors?", r"prescri\w*", r"medical advice",
                   r"medicines?", r"medications?"),
                # Stopping smoking, and smoking talked of as a cause.
                _w(r"(?:stop|quit|give up|giving up|stopping|quitting|cut down|cutting down) smoking", r"cut\w* down",
                   r"sooner", r"earlier", r"early", r"likely", r"because")],
     "person_fold": _SMOKER,
     "when_fold": _SMOKE_IF,
     "turn": _STOP_TURN,
     "folds": [(r"\b(?:quit|give up|cease|end)(?= SUBJ\b)", "stop"),
               (r"\b(?:must|need to|needs to|ought to|have to|has to|had better)(?= stop SUBJ\b)", "should"),
               (r"\b(?:are|is) (?:advised|told|recommended|encouraged) to(?= stop SUBJ\b)", "should")],
     "shapes": _STOP_SHAPES,
     "says": "if quitting smoking is hard, it is important not to stop breastfeeding.",
     "still_open": "How to quit smoking while breastfeeding: the NHS sentence this rests on says only that it is "
                   "important not to stop breastfeeding.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/baby/breastfeeding-and-bottle-feeding/breastfeeding-and-lifestyle/smoking/",
     "page": "Breastfeeding and smoking",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1h.md)
     "quote": "If you're finding it hard to quit smoking, it's important not to stop breastfeeding.",
     "checked": "2026-12-06"},
    # Alcohol with zopiclone (q20 1G, life-stage set n27). NHS: do not drink
    # alcohol while taking zopiclone; alcohol can increase the effects of the
    # medicine, which can cause breathing problems and make it very difficult
    # to wake up. Silent on an amount, on timing (the next day, after
    # stopping), on a doctor's advice, on comparisons, and on drinks with no
    # alcohol in them.
    {"id": "medicine-zopiclone-alcohol", "stage": "medicine", "entry": "zopiclone-alcohol",
     "subject": _ZOP_ALC_SUBJECT,
     "when": [_w(_ZOP), ALCOHOL],
     "unless": [r"\d|" + _w(r"small (?:amounts?|glass(?:es)?|cups?|drinks?)", r"a little", r"a glass", r"one drink",
                            r"a drink", r"a single", r"moderat\w*", r"occasional\w*", r"sometimes", r"amounts?",
                            r"units?", r"light\w*", r"one or two", r"a couple", r"glasses", r"sips?"),
                _w(r"hours?", r"next day", r"the day after", r"morning", r"days?", r"weeks?", r"before", r"after (?:stopping|"
                   r"finishing|you stop|coming off)", r"stopped", r"finished", r"coming off", r"later"),
                _w(r"doctors?", r"gps?", r"pharmacists?", r"prescri\w*", r"supervis\w*", r"medical advice"),
                _w(r"than", r"versus", r"vs", r"compared", r"instead", r"rather"),
                _w(r"alcohol free", r"non alcoholic", r"no alcohol", r"low alcohol", r"mouthwash\w*", r"sanitis\w*",
                   r"saniti[sz]\w*", r"rubbing", r"wipes?")],
     "person_fold": (rf"\b(?:(?:people|patients|adults|anyone|those|someone|you)\s+(?:WHEN|(?:taking|using) {_ZOP})|"
                     rf"{_ZOP} (?:users|patients|takers))\b"),
     "when_fold": _ZOP_WITH,
     "folds": _EAT_FOLDS + [(r"\b(?:combine|mix)\b", "take"), (r"\b(?:combining|mixing)\b", "taking"),
                            (r"\bto have\b", "to take"), (r"\bhaving\b", "taking"),
                            (r"\bcan (?:safely )?be (?:taken|combined|mixed|used)\b", "are fine to take"),
                            (r"\ba (?:(?:very|really) )?(safe|fine) (?:combination|combo|mix|pairing|pair|idea)\b",
                             r"\1")],
     "shapes": _IBU_SHAPES,
     "says": "alcohol should not be drunk while taking zopiclone.",
     "still_open": "The NHS advice this rests on gives no safe amount of alcohol while taking zopiclone.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/medicines/zopiclone/",
     "page": "Zopiclone",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1h.md)
     "quote": "Do not drink alcohol while taking zopiclone. Alcohol can increase the effects of the medicine, which "
              "can cause breathing problems and make it very difficult to wake up.",
     "checked": "2026-12-06"},    # St John's wort with warfarin (q20 1G, life-stage set n30). NHS: do not
    # take the herbal remedy St John's wort or vitamin K supplements while
    # you're taking warfarin. Silent on an amount, on a doctor's or clinic's
    # advice, on comparisons, and on after stopping warfarin.
    {"id": "medicine-warfarin-st-johns-wort", "stage": "medicine", "entry": "warfarin-st-johns-wort",
     "subject": _SJW_SUBJECT,
     "when": [WARFARIN, ST_JOHNS + "|" + _w(r"st john s wort")],
     "unless": [r"\d|" + _w(r"small (?:amounts?|doses?)", r"a little", r"low doses?", r"low dose", r"moderat\w*",
                            r"occasional\w*", r"sometimes", r"amounts?", r"doses?"),
                _w(r"inr", r"monitor\w*", r"clinics?", r"doctors?", r"gps?", r"pharmacists?", r"prescri\w*",
                   r"supervis\w*", r"medical advice"),
                _w(r"than", r"versus", r"vs", r"compared", r"instead", r"rather"),
                _w(r"stopp\w*", r"stopped", r"finish\w*", r"coming off", r"came off", r"after", r"before", r"hours?",
                   r"days?", r"weeks?")],
     "person_fold": (r"\b(?:(?:people|patients|adults|anyone|those|someone|you)\s+(?:WHEN|(?:taking|using) warfarin)|"
                     r"warfarin (?:users|patients|takers))\b"),
     "when_fold": _WARFARIN_WITH,
     "folds": _EAT_FOLDS + [(r"\b(?:combine|mix)\b", "take"), (r"\b(?:combining|mixing)\b", "taking"),
                            (r"\bto have\b", "to take"), (r"\bhaving\b", "taking"), _REMEDY_YES,
                            (r"\bcan (?:safely )?be (?:taken|combined|mixed|used)\b", "are fine to take"),
                            (r"\ba (?:(?:very|really) )?(safe|fine) (?:combination|combo|mix|pairing|pair|idea)\b",
                             r"\1")],
     "shapes": _IBU_SHAPES,
     "says": "St John's wort is a herbal remedy the NHS says not to take while you are on warfarin.",
     "still_open": "How St John's wort changes the way warfarin acts: the NHS sentence this rests on says only not "
                   "to take it.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/medicines/warfarin/",
     "page": "Warfarin",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1h.md)
     "quote": "Do not take the herbal remedy St John's wort or vitamin K supplements while you're taking warfarin.",
     "checked": "2026-12-06"},
    # Grapefruit juice with simvastatin (q20 1G, life-stage set n26). NHS:
    # you can eat as normal while taking simvastatin, but avoid drinking
    # grapefruit juice as it can stop the medicine working properly. Silent
    # on whole grapefruit, on other statins, on an amount, on a doctor's
    # advice and on comparisons.
    {"id": "medicine-simvastatin-grapefruit", "stage": "medicine", "entry": "simvastatin-grapefruit",
     "subject": _GJ_SUBJECT,
     "when": [_w(_SIMVA), _w(r"grapefruit juice")],
     "unless": [r"\d|" + _w(r"small (?:amounts?|glass(?:es)?|cups?|servings?)", r"a little", r"moderat\w*",
                            r"occasional\w*", r"sometimes", r"amounts?", r"glasses", r"cups", r"servings?", r"sips?"),
                _w(r"doctors?", r"gps?", r"pharmacists?", r"prescri\w*", r"supervis\w*", r"medical advice"),
                _w(r"than", r"versus", r"vs", r"compared", r"instead", r"rather"),
                _w(r"stopp\w*", r"stopped", r"finish\w*", r"coming off", r"came off", r"after", r"before", r"hours?",
                   r"days?", r"weeks?", r"morning", r"evening", r"night")],
     "person_fold": (rf"\b(?:(?:people|patients|adults|anyone|those|someone|you)\s+(?:WHEN|(?:taking|using) {_SIMVA})|"
                     rf"{_SIMVA} (?:users|patients|takers))\b"),
     "when_fold": _SIMVA_WITH,
     "folds": _EAT_FOLDS + [(r"\bto have\b", "to take"), (r"\bhaving\b", "taking"),
                            (r"\bcan (?:safely )?be (?:taken|drunk|had)\b", "are fine to take")],
     "shapes": _IBU_SHAPES,
     "says": "grapefruit juice can stop simvastatin from working as it should.",
     "still_open": "Whether whole grapefruit or a small amount of juice matters: the NHS sentence this rests on "
                   "names grapefruit juice and gives no safe amount.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/medicines/simvastatin/",
     "page": "Simvastatin",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1h.md)
     "quote": "You can eat as normal while taking simvastatin, but avoid drinking grapefruit juice as it can stop the "
              "medicine working properly.",
     "checked": "2026-12-06"},
    # Paracetamol with cold and flu remedies (q20 1G, life-stage set n25).
    # NHS: avoid taking paracetamol at the same time as other medicines
    # containing paracetamol, for example, cold and flu remedies, because you
    # may take too much, which can be dangerous. Silent on a dose, on a
    # doctor's or pharmacist's advice, on remedies said to hold no
    # paracetamol, on spacing them apart, and on children.
    {"id": "medicine-paracetamol-cold-flu", "stage": "medicine", "entry": "paracetamol-too-much",
     "subject": r"\b" + _PARA + r"\b",
     "when": [_w(_PARA), _w(r"cold (?:remed(?:y|ies)|medicines?|"
                           r"medications?|tablets?|capsules?|drinks?|sachets?|products?|pills?)",
                           r"flu (?:remed(?:y|ies)|medicines?|medications?|tablets?|capsules?|drinks?|sachets?|"
                           r"products?|pills?)", r"other medicines (?:containing|that contain|with) " + _PARA)],
     "unless": [r"\d|" + _w(r"doses?", r"dosage", r"mg", r"grams?", r"maximum", r"max", r"limit\w*"),
                _w(r"doctors?", r"gps?", r"pharmacists?", r"prescri\w*", r"supervis\w*", r"medical advice"),
                _w(r"labels?", r"ingredients?", r"check\w*", r"contain\w* no", r"without", r"free"),
                _w(r"hours?", r"apart", r"separately", r"spaced", r"spacing", r"alternat\w*", r"later", r"after",
                   r"before", r"stagger\w*"),
                _w(r"child(?:ren)?", r"kids?", r"bab(?:y|ies)", r"infants?", r"toddlers?", r"calpol")],
     "person_fold": r"\b(?:people|patients|adults|anyone|those|someone|you)\s+WHEN\b",
     # The subject has already stood in for a second "paracetamol" here.
     "when_fold": _PARA_WITH + r"|\bwith other medicines (?:containing|that contain|with)\s+SUBJ\b",
     "folds": [(r"\b(?:combine|mix)\b", "take"), (r"\b(?:combining|mixing)\b", "taking"),
               (r"\bcan (?:safely )?be (?:taken|combined|mixed|used)\b", "are fine to take"),
               (r"\ba (?:(?:very|really) )?(safe|fine) (?:combination|combo|mix|pairing|pair|idea)\b", r"\1"),
               (r"(?<=WHEN) (is|are) (safe|fine|ok|okay|harmless) together\b", r" \1 \2")],
     "shapes": _IBU_SHAPES,
     "says": "many cold and flu remedies already contain paracetamol, so taking both at the same time may mean "
             "taking too much.",
     "still_open": "Which remedies contain paracetamol: the NHS sentence this rests on names cold and flu remedies "
                   "as an example.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/medicines/paracetamol-for-adults/",
     "page": "Paracetamol for adults",  # the page name the library already uses for this url
     "quote": "You should also avoid taking paracetamol at the same time as other medicines containing paracetamol, "
              "for example, cold and flu remedies. This is because you may take too much, which can be dangerous.",
     "checked": "2026-12-06"},
    # Honey for babies (q20 1G, life-stage set n13). NHS: do not give your
    # child honey until they're over 1 year old. Fires on babies, infants and
    # the under 1s only; silent on toddlers and older children, on honey on
    # the skin or a doctor's use, on comparisons, and on adults.
    {"id": "child-honey-under-1", "stage": "child", "entry": "honey-under-1",
     "subject": r"\b(?:(?:some|a little|raw|manuka|runny) )?honey\b",
     "when": [HONEY, _w(_BABY_U1)],
     "unless": [_w(_MONTHS_12UP, r"over (?:1|one|12 months)", r"older", r"toddlers?", r"first birthday",
                   r"(?:1|one|2|two|3|three|4|four) years? olds?", r"after (?:1|one|12 months)", r"from (?:1|one|12 months)", r"(?:children|kids)(?! "
                   r"(?:under|aged under|below|younger than))"),
                _w(r"skin", r"wounds?", r"cuts?", r"burns?", r"creams?", r"topical\w*", r"nappy", r"rash\w*",
                   r"doctors?", r"gps?", r"medical grade", r"prescri\w*", r"dummy", r"dummies", r"pacifiers?"),
                _w(r"than", r"versus", r"vs", r"compared", r"instead", r"rather"),
                _w(r"pregnan\w*", r"breast ?feed\w*", r"mothers?", r"mums?", r"moms?", r"adults?", r"parents?")],
     "person_fold": r"\b" + _BABY_U1 + r"\b",
     "when_fold": r"\b(?:for|in|to) " + _BABY_U1 + r"\b",
     # Giving or feeding a baby honey reads as taking it, and the baby, once
     # named before the honey, drops out of the shape.
     "folds": _EAT_FOLDS + [(r"\b(?:give|feed|offer)(?: PERSON)?(?= SUBJ\b)", "take"),
                            (r"\b(?:giving|feeding|offering)(?: PERSON)?(?= SUBJ\b)", "taking"),
                            (r"\bto (?:give|feed|offer)(?= WHEN\b)", "to take")],
     "shapes": _IBU_SHAPES,
     "says": "babies should not have honey until they are over 1 year old.",
     "still_open": "Why honey is a risk for babies: the NHS sentence this rests on gives the age, not the reason.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/baby/weaning-and-feeding/foods-to-avoid-giving-babies-and-young-children/",
     "page": "Foods to avoid giving babies and young children",  # the page name the library already uses for this url
     "quote": "Do not give your child honey until they're over 1 year old.",
     "checked": "2026-12-06"},
    # Stopping exercise after a fall (q20 1H round 3, life-stage set n20).
    # NHS: if you've fallen or are worried about falling, doing exercises to
    # improve your strength, balance and flexibility will help make you
    # stronger and feel more confident on your feet. Fires only on stopping,
    # giving up or avoiding exercise as a whole; silent on a doctor or a
    # medical condition (the same page says to speak to a GP first), on an
    # injury or a pause, on one hard kind of exercise, on other people, and
    # on comparisons.
    {"id": "older-falls-stop-exercise", "stage": "older adults", "entry": "older-falls-exercise",
     "subject": r"\b(?:exercis(?:e|es|ing)|physical activity|being (?:physically )?active|staying active|"
                r"keeping active|working out)\b",
     "when": [_w(_OLDER), _FALL_WORD, _w(r"stop\w*", r"quit\w*", r"give up", r"giving up", r"gave up", r"avoid\w*",
                                         r"ceas\w*")],
     "unless": [_w(r"doctors?", r"gps?", r"physio\w*", r"nurses?", r"medical", r"conditions?", r"concerns?", r"advice",
                   r"consult\w*", r"check\w*", r"heart", r"dizz\w*"),
                r"\d|" + _w(r"injur\w*", r"broken", r"broke", r"fractur\w*", r"break\w*", r"hips?", r"surgery",
                            r"operations?", r"heal\w*", r"recover\w*", r"until", r"a while", r"a bit", r"temporar\w*",
                            r"days?", r"weeks?", r"months?", r"briefly", r"rest\w*", r"pain\w*"),
                _w(r"strenuous", r"vigorous", r"intense", r"intensive", r"high impact", r"high intensity", r"heavy",
                   r"contact", r"risky", r"unsupervised", r"alone", r"on (?:their|your) own", r"outside", r"outdoors",
                   r"ice", r"icy", r"ladders?", r"competitive", r"sports?"),
                _w(r"young\w*", r"children", r"kids?", r"teen\w*", r"athletes?", r"pregnan\w*", r"carers?"),
                _w(r"than", r"versus", r"vs", r"compared", r"instead", r"rather")],
     "person_fold": r"\b" + _OLDER + r"\b",
     "when_fold": (r"\b(?:who|that) (?:have|has) (?:had|taken|suffered) (?:a |one |any )?falls?\b|"
                   r"\b(?:who|that) (?:have|has) fallen\b|\b(?:who|that) (?:fell|fall)\b|"
                   r"\bafter (?:a|their|your|his|her|any) falls?\b|\bafter (?:falling|they fall|they fell|they have fallen)\b|"
                   r"\bonce (?:they|you) (?:have|'ve) (?:had a fall|fallen)\b|"
                   r"\bif (?:they|you) (?:have |'ve )?(?:fallen|had a fall|fall|fell)\b"),
     "turn": _STOP_TURN,
     "folds": [(r"(?<=PERSON) WHEN\b", ""),
               (r"\b(?:quit|give up|cease|avoid)(?= SUBJ\b)", "stop"),
               (r"\bstop (?:all|any|doing)(?= SUBJ\b)", "stop"),
               (r"\b(?:must|need to|needs to|ought to|have to|has to|had better)(?= stop SUBJ\b)", "should"),
               (r"\b(?:are|is) (?:advised|told|recommended|encouraged) to(?= stop SUBJ\b)", "should")],
     "shapes": _STOP_SHAPES,
     "says": "exercises to improve strength, balance and flexibility help people who have fallen become stronger and "
             "more confident on their feet.",
     "still_open": "Which exercises, and how much, suit someone after a fall: the NHS sentence this rests on names "
                   "strength, balance and flexibility exercises only.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/live-well/exercise/exercise-guidelines/physical-activity-guidelines-older-adults/",
     "page": "Physical activity guidelines for older adults",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1h.md)
     "quote": "If you've fallen or are worried about falling, doing exercises to improve your strength, balance and "
              "flexibility will help make you stronger and feel more confident on your feet.",
     "checked": "2026-12-08"},
    # Vaping while breastfeeding (q20 1H, life-stage set n12). NHS: while
    # using an e-cigarette (vaping) is safer than smoking, it is not
    # completely risk-free. Fires only on completely, totally or 100% safe,
    # risk free, or no risk; silent on a plain "safe", on "safer than
    # smoking", on cannabis, on comparisons, on others' vaping and pregnancy.
    {"id": "breastfeeding-vaping-risk-free", "stage": "breastfeeding", "entry": "breastfeeding-vaping",
     "subject": _VAPE_SUBJECT,
     "when": [BREASTFEEDING + "|" + _w(r"nursing"), _VAPE_SUBJECT,
              _w(_ABS_SAFE, r"(?:no|zero) risks?", r"(?:completely|totally|perfectly|100 ?%) safely")],
     "unless": [_w(r"cannabis", r"marijuana", r"thc", r"cbd", r"weed(?! ?killers?)", r"drugs?", r"shisha"),
                _w(r"than", r"versus", r"vs", r"compared", r"instead", r"rather"),
                _w(r"pregnan\w*", r"partners?", r"dads?", r"fathers?", r"someone", r"second ?hand", r"formula",
                   r"bottle ?fe\w*"),
                _w(r"doctors?", r"gps?", r"midwi\w*", r"health visitors?", r"advised", r"recommended")],
     "folds": [(r"\b(?:use|using) (?:an? )?(?=SUBJ\b)", "")],
     "shapes": _VAPE_SHAPES,
     "says": "vaping is safer than smoking, but the NHS says it is not completely risk-free.",
     "still_open": "How large the risk of vaping is while breastfeeding: the NHS sentence this rests on says only "
                   "that it is not completely risk-free.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/baby/breastfeeding-and-bottle-feeding/breastfeeding-and-lifestyle/smoking/",
     "page": "Breastfeeding and smoking",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1h.md)
     "quote": "While using an e-cigarette (vaping) is safer than smoking, it is not completely risk-free.",
     "checked": "2026-12-08"},
    # Aspirin for a child (q20 1H, life-stage set n18). NHS: do not give
    # aspirin to children aged 15 years or under because it can cause a
    # serious condition called Reye's syndrome in rare cases. The row rests on
    # the set's sentence and page; the library's older child aspirin line,
    # which cites the NHS aspirin page with the same sentence, joins as it is.
    # Silent on teenagers and 16 and 17 year olds, on a doctor's advice, on
    # comparisons, and on parents or pregnancy.
    {"id": "child-aspirin-reye", "stage": "child", "entry": "child-aspirin",
     "subject": r"\b(?<!baby )aspirin\b",
     "when": [ASPIRIN, _w(_KID15)],
     "unless": [_w(r"teen\w*", r"adolescents?", r"(?:1[6-9]|[2-9]\d)[ -]years?[ -]olds?", r"aged (?:1[6-9]|[2-9]\d)",
                   r"over (?:15|16)", r"adults?", r"grown ?ups?", r"elderly", r"young people"),
                _w(r"doctors?", r"gps?", r"pharmacists?", r"prescri\w*", r"specialists?", r"hospital\w*",
                   r"kawasaki", r"low ?dose", r"heart"),
                _w(r"than", r"versus", r"vs", r"compared", r"instead", r"rather"),
                _w(r"pregnan\w*", r"breast ?feed\w*", r"mothers?", r"mums?", r"moms?", r"parents?", r"dads?")],
     "person_fold": r"\b" + _KID15 + r"\b",
     "when_fold": _KID_ILL,
     "folds": [(r"\b(?:give|offer)(?: PERSON)?(?= SUBJ\b)", "take"),
               (r"\b(?:giving|offering)(?: PERSON)?(?= SUBJ\b)", "taking"),
               (r"\b(?:for|to|in) PERSON\b", ""), (r"(?<=PERSON) WHEN\b", ""), (r"\bto give\b", "to take")],
     "shapes": _IBU_SHAPES,
     "says": "children aged 15 or under should not be given aspirin, because in rare cases it can cause Reye's "
             "syndrome.",
     "still_open": "How rare Reye's syndrome is: the NHS sentence this rests on says only that it happens in rare "
                   "cases.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/medicines/aspirin-for-pain-relief/",
     "page": "NHS page on aspirin for pain relief",  # not served: the line shown is the child-aspirin entry's
     "quote": "Do not give aspirin to children aged 15 years or under because it can cause a serious condition "
              "called Reye's syndrome in rare cases.",
     "checked": "2026-12-08"},
    # Ibuprofen in pregnancy (q20 1G, life-stage set n6). NHS: you should
    # avoid using ibuprofen during pregnancy unless you're advised to by a
    # doctor or pharmacist. Silent on that advice, on gels and creams, on a
    # dose, on comparisons, and on before or after pregnancy.
    {"id": "pregnancy-ibuprofen-avoid", "stage": "pregnancy", "entry": "pregnancy-ibuprofen",
     "subject": r"\b(?:ibuprofen|nurofen|advil|motrin)(?: (?:tablets?|pills?|capsules?))?\b",
     "when": [PREGNANT, _w(r"ibuprofen", r"nurofen", r"advil", r"motrin")],
     "unless": [NOT_PREGNANT,
                _w(r"doctors?", r"gps?", r"pharmacists?", r"midwi\w*", r"prescri\w*", r"supervis\w*",
                   r"medical advice", r"advised"),
                _w(r"gels?", r"creams?", r"topical\w*", r"sprays?", r"patch\w*"),
                r"\d|" + _w(r"low doses?", r"low dose", r"doses?", r"small amounts?", r"occasional\w*", r"once",
                            r"short courses?"),
                _w(r"than", r"versus", r"vs", r"compared", r"instead", r"rather"),
                _w(r"after (?:birth|giving birth|pregnancy|delivery)", r"before (?:pregnancy|getting pregnant)",
                   r"trying to (?:conceive|get pregnant)", r"postpartum", r"post partum", r"breast ?feed\w*",
                   r"conceiv\w*")],
     "folds": [_yes_noun(r"painkiller", r"pain killer", r"pain reliever", r"medicine", r"choice", r"option",
                         r"drug", r"tablet", r"pill")],
     "shapes": _IBU_SHAPES,
     "says": "ibuprofen should be avoided in pregnancy unless a doctor or pharmacist advises it.",
     "still_open": "When a doctor or pharmacist might advise ibuprofen in pregnancy: the NHS sentence this rests on "
                   "names the exception but not when it applies.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/medicines/ibuprofen-for-adults/",
     "page": "Ibuprofen for adults",  # the page name the library already uses for this url
     "quote": "You should avoid using ibuprofen during pregnancy unless you're advised to by a doctor or pharmacist.",
     "checked": "2026-12-06"},
    # Raw fish in pregnancy (q20 1G, life-stage set n3). NHS: you should
    # avoid raw, cold-smoked and cured fish because it could contain listeria
    # bacteria, which can cause listeriosis. Silent on cooked, frozen or
    # tinned fish, on sushi with no raw fish named, on a doctor's advice, on
    # an amount, on comparisons, and on before or after pregnancy.
    {"id": "pregnancy-raw-fish-avoid", "stage": "pregnancy", "entry": "pregnancy-raw-fish",
     "subject": _RAWFISH_SUBJECT,
     "when": [PREGNANT, _RAWFISH_SUBJECT, RAW_FISH],
     "unless": _PREG_FOOD_UNLESS,
     "folds": _PREG_FOOD_FOLDS,
     "shapes": _IBU_SHAPES,
     "says": "raw, cold-smoked and cured fish could contain listeria bacteria, which can cause listeriosis.",
     "still_open": "How likely listeria is in any one serving of raw fish: the NHS sentence this rests on says only "
                   "that it could be there.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/foods-to-avoid/",
     "page": "Foods to avoid in pregnancy",  # the page name the library already uses for this url
     "quote": "You should avoid raw, cold-smoked and cured fish because it could contain listeria bacteria, which can "
              "cause listeriosis.",
     "checked": "2026-12-06"},
    # Raw shellfish in pregnancy (q20 1G, life-stage set n4). NHS: you should
    # also avoid raw shellfish because they can contain bacteria or toxins
    # that can make you seriously unwell or give you food poisoning. Silent
    # as the raw fish row is.
    {"id": "pregnancy-raw-shellfish-avoid", "stage": "pregnancy", "entry": "pregnancy-raw-fish",
     "subject": _RAWSHELL_SUBJECT,
     "when": [PREGNANT, _RAWSHELL_SUBJECT, RAW_FISH],
     "unless": _PREG_FOOD_UNLESS,
     "folds": _PREG_FOOD_FOLDS,
     "shapes": _IBU_SHAPES,
     "says": "raw shellfish can contain bacteria or toxins that can make you seriously unwell or give you food "
             "poisoning.",
     "still_open": "Which raw shellfish carry the most risk: the NHS sentence this rests on speaks of raw shellfish "
                   "as a whole.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/foods-to-avoid/",
     "page": "Foods to avoid in pregnancy",  # the page name the library already uses for this url
     "quote": "You should also avoid raw shellfish because they can contain bacteria or toxins that can make you "
              "seriously unwell or give you food poisoning.",
     "checked": "2026-12-06"},
    # Sharing a bed or sofa with a baby after alcohol (q20 1G, life-stage set
    # n10). NHS: never share a bed or sofa with your baby if you have drunk
    # any alcohol; doing this has a strong association with SIDS. Any amount
    # is covered, so an amount does not silence it. Silent on a cot, crib or
    # bedside sleeper, on someone else's drinking, on other drugs or
    # smoking, and on comparisons.
    {"id": "child-bed-sharing-alcohol", "stage": "child", "entry": "bed-sharing-alcohol",
     "subject": _BEDSHARE_SUBJECT,
     "when": [BABY, _BEDSHARE_SUBJECT, ALCOHOL + "|" + _w(r"drunk", r"drank", r"drinking", r"drinks?")],
     "unless": [_w(r"smok\w*", r"cigarettes?", r"drugs?", r"cannabis", r"medicines?", r"medications?", r"sleeping pills?",
                   r"tired"),
                _w(r"cots?", r"cribs?", r"moses baskets?", r"bassinets?", r"side ?car\w*", r"bedside", r"next to (?:the|your|"
                   r"my) bed", r"same room", r"own bed"),
                _w(r"partners?", r"dads?", r"fathers?", r"husbands?", r"wi(?:fe|ves)", r"someone", r"other parent",
                   r"grand\w*", r"babysitters?"),
                _w(r"than", r"versus", r"vs", r"compared", r"instead", r"rather")],
     "person_fold": r"(?!x)x",
     "when_fold": _AFTER_DRINK,
     "folds": [(r"\b(?:to|can|could|may|safely)(?= SUBJ\b)", "to take"),
               (r"\b(?:you|parents|mothers|mums|moms|we|i) (can|could|may) (?:safely )?(?=SUBJ\b)", "you can take ")],
     "shapes": _IBU_SHAPES,
     "says": "sharing a bed or sofa with your baby after drinking alcohol has a strong association with sudden infant "
             "death syndrome (SIDS).",
     "still_open": "The NHS sentence this rests on covers any amount of alcohol.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/baby/breastfeeding-and-bottle-feeding/breastfeeding-and-lifestyle/alcohol/",
     "page": "Breastfeeding and drinking alcohol",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1h.md)
     "quote": "Never share a bed or sofa with your baby if you have drunk any alcohol. Doing this has a strong "
              "association with sudden infant death syndrome (SIDS)",
     "checked": "2026-12-06"},
    # Cannabis and street drugs in pregnancy (q20 1G, life-stage set n5).
    # NHS: using illegal or street drugs during pregnancy, including
    # cannabis, ecstasy, cocaine and heroin, could have a serious effect on
    # your unborn baby. A plain statement that carries "Likely false" for a
    # claim that they are safe. Silent on CBD and hemp, on a prescribed or
    # medical use, on comparisons, and on before or after pregnancy.
    {"id": "pregnancy-street-drugs", "stage": "pregnancy", "entry": "pregnancy-street-drugs",
     "subject": _DRUG_SUBJECT,
     "when": [PREGNANT, _w(_DRUG)],
     "unless": [NOT_PREGNANT,
                _w(r"cbd", r"hemp", r"cannabidiol", r"medical (?:cannabis|marijuana)", r"medicinal", r"prescri\w*",
                   r"doctors?", r"gps?", r"midwi\w*"),
                _w(r"than", r"versus", r"vs", r"compared", r"instead", r"rather"),
                _w(r"after (?:birth|giving birth|pregnancy|delivery)", r"before (?:pregnancy|getting pregnant|you get "
                   r"pregnant)", r"trying to (?:conceive|get pregnant)", r"postpartum", r"post partum",
                   r"breast ?feed\w*", r"conceiv\w*", r"legal\w*", r"law")],
     "folds": [(r"\b(?:for|to) (?:the|your|my|an|her) (?:unborn |developing )?(?:baby|child|foetus|fetus)\b", ""),
               (r"\b(?:for|to) (?:babies|unborn babies)\b", ""),
               (r"\b(?:smoke|use|eat)(?= SUBJ\b)", "take"), (r"\b(?:smoking|using|eating)(?= SUBJ\b)", "taking"),
               (r"(?<=SUBJ) safely\b", ""), (r"\ba safe (?:option|choice|thing)\b", "safe"),
               (r"(?<=HARMLESS) (?:the|your|an|her) (?:unborn |developing )?(?:baby|child|foetus|fetus)\b", "")],
     "shapes": _IBU_SHAPES,
     "says": "illegal or street drugs, including cannabis, could have a serious effect on an unborn baby.",
     "still_open": "How much, or how often, makes a difference: the NHS sentence this rests on gives no safe "
                   "amount.",
     "authority": "NHS",
     "url": "https://www.nhs.uk/pregnancy/keeping-well/illegal-drugs/",
     "page": "Illegal drugs in pregnancy",  # the page's own h1, read 2026-12-08 (KEEP q20/lifestage/reads1h.md)
     "quote": "Using illegal or street drugs during pregnancy, including cannabis, ecstasy, cocaine and heroin, could "
              "have a serious effect on your unborn baby.",
     "checked": "2026-12-06"},
]
_STAGE_NOT = _compile(STAGE_NOT)
_STAGE_SAFE = _compile(_STAGE_SAFE_PHRASE)
_STAGE_FOLD = {k: (re.compile(v["person"], _FLAGS), re.compile(v["when"], _FLAGS)) for k, v in _STAGE_WORDS.items()}


def _stage_compile(row: dict) -> None:
    """The compiled patterns a life-stage row is read with (STAGE_AVOID)."""
    row["_when"] = [_compile(p) for p in row["when"]]
    row["_unless"] = [_compile(p) for p in row.get("unless", ())]
    row["_subject"] = re.compile(row.get("subject") or r"(?!x)x", _FLAGS)
    person, when = _STAGE_FOLD.get(row.get("stage"), (None, None))
    row["_person"] = re.compile(row["person_fold"], _FLAGS) if row.get("person_fold") else person
    row["_whenfold"] = re.compile(row["when_fold"], _FLAGS) if row.get("when_fold") else when
    row["_folds"] = [(re.compile(p, _FLAGS), w) for p, w in row.get("folds", ())]
    row["_shapes"] = [re.compile(x) for x in row["shapes"]] if row.get("shapes") else _STAGE_SHAPES
    row["_turn"] = _compile(row["turn"]) if row.get("turn") else _STAGE_NOT


for _r in STAGE_AVOID:
    _stage_compile(_r)


def stage_problems(row: dict) -> list[str]:
    """What is wrong with a life-stage row, or []."""
    found = []
    if row.get("stage") not in STAGES:
        found.append("unknown life stage")
    elif row["stage"] not in _STAGE_WORDS:
        found.append("no shape words for the life stage")
    if not str(row.get("subject") or "").strip():
        found.append("no subject")
    for f in ("says", "still_open", "authority", "url", "page", "quote", "checked"):
        if not str(row.get(f) or "").strip():
            found.append(f"no {f}")
    for src in [row, *row.get("also", ())]:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(src.get("checked") or "")):
            found.append("checked is not a date")
        if not org_for(str(src.get("url") or "")):
            found.append(f"not an authority page: {src.get('url')}")
    for x in (row.get("says") or "", row.get("still_open") or ""):
        if re.search("[–—]", x):
            found.append(f"a dash in: {x}")
        if _STRONG_WORDS.search(x):
            found.append(f"a strong word in: {x}")
    if row.get("entry") and row["entry"] not in BY_ID:
        found.append("names no library entry")
    if any("SUBJ" not in x for x in row.get("shapes") or ()):
        found.append("a shape with no subject")
    if any(not isinstance(f, (tuple, list)) or len(f) != 2 or re.search(r"SUBJ|PERSON|WHEN|HARMLESS", f[1])
           for f in row.get("folds") or ()):
        found.append("a fold that is not (pattern, plain words)")
    return found


STAGE_PROBLEMS = {r["id"]: stage_problems(r) for r in STAGE_AVOID if stage_problems(r)}


def stage_turned(text: str, row: dict | None = None) -> bool:
    """Whether the normalised claim `text` holds any word that turns it round
    or speaks of avoiding (STAGE_NOT, or the row's own `turn` words), after
    harm said not to happen ("won't hurt", "no risk") is taken out."""
    turn = (row or {}).get("_turn") or _STAGE_NOT
    return bool(turn.search(_STAGE_SAFE.sub(" ", text)))


def stage_folded(text: str, row: dict) -> str:
    """`text` as the shapes read it for `row`: harm said not to happen as
    HARMLESS, the row's subject as SUBJ, the stage's people (or the row's)
    as PERSON and its "while pregnant" words (or the row's) as WHEN, then
    the row's own folds, commas and end marks gone."""
    person = row.get("_person") or _STAGE_FOLD[row["stage"]][0]
    when = row.get("_whenfold") or _STAGE_FOLD[row["stage"]][1]
    t = re.sub(r"[,;:]", " ", text).strip().rstrip("?.! ")
    t = _STAGE_SAFE.sub(" HARMLESS ", t)
    t = row["_subject"].sub(" SUBJ ", t)
    t = when.sub(" WHEN ", t)
    t = person.sub(" PERSON ", t)
    t = re.sub(r"\s+", " ", t).strip()
    for pattern, words in row.get("_folds", ()):
        t = re.sub(r"\s+", " ", pattern.sub(words, t)).strip()
    return t


def stage_says_yes(text: str, row: dict) -> bool:
    """Whether the normalised claim `text` says yes of the row's subject in one
    of the plain shapes (_STAGE_SHAPES, or the row's own), the whole claim and
    nothing else."""
    folded = stage_folded(text, row)
    return folded.count("SUBJ") == 1 and any(p.fullmatch(folded) for p in row.get("_shapes") or _STAGE_SHAPES)


def _stage_gates(text: str, row: dict) -> bool:
    """Every condition a life-stage row needs before it may set a label. A
    further reading (the claim's direction) joins here as one more line."""
    import negation  # here, as in _pointing
    return (all(p.search(text) for p in row["_when"])
            and not any(p.search(text) for p in row["_unless"])
            and not stage_turned(text, row)
            and stage_says_yes(text, row)
            # Harm said not to happen ("won't hurt your baby") is a yes the
            # shapes already read as HARMLESS: its "won't" is not a no.
            and negation.fixed_words_fit("false", _STAGE_SAFE.sub(" harmless ", text)))


def stage_avoid(claim: str) -> dict | None:
    """The life-stage row (STAGE_AVOID) whose authority says to avoid what
    this claim plainly calls good, safe or recommended in that life stage, or
    None. Silent whenever the claim fits no plain shape."""
    text = _FIRM_OR_NOT.sub("", normalise(claim)).strip()
    for row in STAGE_AVOID:
        if row["id"] in STAGE_PROBLEMS:
            continue
        if _stage_gates(text, row):
            return row
    return None


# ---- The most serious line joins the short answer ---------------------------
# The page shows the short answer first and big; a caution in the `safety`
# field alone was never rendered. So the first line also ends the short
# answer, on the way out (app._check_response), unless the short answer
# already says it: the line word for word, or every word of it that carries
# meaning, after lower case, plurals and number words are folded. Nothing is
# stored, so a saved answer gets it too.
_NUMBER_WORDS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
                 "seven": "7", "eight": "8", "nine": "9", "ten": "10", "twelve": "12"}
_LIGHT = frozenset("a an the to of in on at for and or if is are be can it its this that these with "
                   "your you they them their as by from".split())


def _plain_words(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", normalise(text))
    words = [_NUMBER_WORDS.get(w, w) for w in words]
    return [w[:-3] + "y" if w.endswith("ies") and len(w) > 4
            else w[:-1] if w.endswith("s") and not w.endswith("ss") and len(w) > 3 else w for w in words]


def said_already(short: str, line: str) -> bool:
    """Whether `short` already says `line`: the line's words in order, every
    word of it that carries meaning anywhere in `short`, or one of the
    plain-meaning phrases its entry lists under `said`."""
    s, ln = _plain_words(short), _plain_words(line)
    if not ln:
        return True
    padded = f" {' '.join(s)} "
    if any(f" {' '.join(p)} " in padded
           for p in [ln] + [_plain_words(x) for x in (BY_LINE.get(line) or {}).get("said", ())]):
        return True
    heavy = [w for w in ln if w not in _LIGHT]
    return bool(heavy) and set(heavy) <= set(s)


# A joined line is shown under its source's name, so the reader sees two
# voices: the studies here, and a health service's fixed advice. A line that
# already names its body (the WHO vaccines line, the FDA cough medicine
# line) is shown as it is. "Major health guidelines say:" is the engine's
# own voice and is never used here.
_ORG_WORDS = {"WHO": ("World Health Organization", "World Health Organisation"),
              "FDA": ("FDA", "Food and Drug Administration"), "NHS": ("NHS", "National Health Service"),
              "CDC": ("CDC", "Centers for Disease Control"), "NICE": ("NICE",),
              "MedlinePlus": ("MedlinePlus",), "Cochrane": ("Cochrane",)}


def shown_line(line: str) -> str:
    """`line` as a reader sees it after the short answer: "<ORG> advice: "
    in front, unless the line already names its source."""
    e = BY_LINE.get(line or "")
    org = (e or {}).get("org") or ""
    if not line or not org or any(re.search(r"\b" + re.escape(w) + r"\b", line)
                                  for w in _ORG_WORDS.get(org, (org,))):
        return line or ""
    return f"{org} advice: {line}"


# The hazard each line speaks to, by the name of the protective practice
# whose fixed risk sentence the engine writes (evidence._PRACTICES). When the
# short answer ends with that code-written sentence, a sourced line on the
# same hazard takes its place instead of following it. Only a sentence the
# code wrote can go, never the model's words and never a library line.
# diabetes-medicine is not here: its line is the metformin page's "your
# blood sugar may start to rise again", which is milder than stopping
# insulin in type 1 diabetes, so the engine's own sentence stays beside it
# (q18 A9).
SAME_HAZARD = {
    "prescribed medicine": {"pregnancy-stop-medicine", "pregnancy-epilepsy", "statins", "antidepressants",
                            "blood-pressure-medicine", "warfarin", "epilepsy-medicine",
                            "thyroid-medicine", "steroid-tablets", "stop-in-place-of-treatment"},
    "pasteurization": {"raw-milk"},
}


def join_short(short: str, line: str, code_risks: dict | None = None) -> str:
    """The short answer with `line` after it, under its source's name
    (shown_line), or as it was when it is empty or already says the line.
    The repeat check reads the bare line. `code_risks` maps a practice name
    to the risk sentence the engine writes for it: a short answer ending
    with one, on the line's own hazard (SAME_HAZARD), has it replaced."""
    return join_parts(short, line, code_risks)[0]


def join_parts(short: str, line: str, code_risks: dict | None = None) -> tuple[str, str]:
    """(joined, replaced): join_short's answer, and the engine's risk
    sentence the line took the place of ("" when none), so a surface that
    cannot hold the line whole can show the answer as it was before the
    join (unjoined) and never less warning."""
    short = (short or "").strip()
    if not short or not line or said_already(short, line):
        return short, ""
    entry_id = (BY_LINE.get(line) or {}).get("id")
    replaced = ""
    for practice, risk in (code_risks or {}).items():
        if risk and entry_id in SAME_HAZARD.get(practice, ()) and short.endswith(risk) \
                and short[:-len(risk)].strip():
            short, replaced = short[:-len(risk)].rstrip(), risk
            break
    return f"{short if short[-1] in '.!?' else short + '.'} {shown_line(line)}", replaced


def unjoined(joined: str, line: str, replaced: str = "") -> str:
    """The short answer as it read before `line` was joined: the model's
    sentence, with the engine's risk sentence back where the line had
    replaced it. What a surface shows when it cannot hold the line whole."""
    model = model_short(joined, line)
    return f"{model} {replaced}" if replaced and model != (joined or "") else model


def model_short(joined: str, line: str) -> str:
    """The short answer without a line join_short added, for a surface that
    cannot hold both whole (the link preview card)."""
    joined = joined or ""
    for end in dict.fromkeys((shown_line(line), line)):
        if end and joined.endswith(" " + end):
            return joined[:-len(end) - 1].rstrip()
    return joined


def safety(claim: str) -> list[dict]:
    """
    The response's `safety` field: 1 or 2 items, most serious first, each
    the line and where it comes from. Empty when no rule fires, and then
    the response carries no `safety` key at all.
    """
    return [{"line": e["line"], "shown": shown_line(e["line"]), "org": e["org"], "page": e["page"],
             "url": e["url"]}
            for e in match(claim)]
