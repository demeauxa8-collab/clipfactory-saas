"""The sentences of every other message a creator receives, and what is wrong with each.

Read on folded text: no accent, no capital, a plain apostrophe. A pattern that is one word is
forgiven when the video itself says it. Only French and English have a list.
"""

WORN = {
    "fr": (
        (r"j'espere que|je me permets|n'hesitez?\b|au plaisir|cordialement|bien a (?:toi|vous)|belle journee|bonne continuation|dans l'attente", "formule que tout le monde écrit"),
        (r"petite question|rapide question|petit message|je (?:t|v)(?:'|e |ous )(?:ecris|contacte)|je tenais a|je voulais (?:te|vous)", "on se racle la gorge avant de parler"),
        (r"j'(?:ai )?ador\w+|(?:grand|gros) fan|suis fan|je kiffe|\bbravo\b|felicitations|chapeau", "compliment"),
        (r"(?:ton|votre) (?:contenu|travail|univers|talent|energie)\b", "compliment qui irait à n'importe qui"),
        (r"\b(?:super|superbe|genial\w*|incroyable\w*|excellent\w*|magnifique\w*|impressionnant\w*|puissant\w*|percutant\w*|captivant\w*|authentique\w*|savoureu\w+|pepite\w*|hilarant\w*|memorable\w*)\b", "adjectif qui flatte au lieu de raconter"),
        (r"merite (?:d|qu)|vaut de l'or|parfait\w* pour|ideal\w* pour|le genre de|du potentiel|a tout pour|cartonn\w+", "explique pourquoi le passage est bon au lieu de le raconter"),
        (r"\b(?:boost\w*|explos\w*|viral\w*|buzz\w*|visibilite|audience|algorithme\w*|percer|engagement|communaute|notoriete)\b", "vocabulaire de vendeur"),
        (r"\b(?:opportunite\w*|collab\w*|partenariat\w*|prestation\w*|solution\w*|gratuit\w*|sans engagement)\b", "vocabulaire de vendeur"),
        (r"un (?:petit |rapide )?(?:appel|call)\b|on s'appelle|en visio|rendez-vous|(?:tes|vos) disponibilites|quand (?:es-tu|etes-vous) (?:dispo|libre)", "demande un rendez-vous, on n'en est pas là"),
        (r"(?:suis|sommes) tombes? sur|(?:m'a|m'ont|nous a) (?:fait (?:rire|sourire|marrer)|marque|touche|scotche)|j'ai (?:ri|souri|rigole|pleure)\b|mon (?:moment|passage) prefere", "sentiment que personne ne t'a dit"),
        (r"je (?:te|vous) suis\b|j'ai (?:tout )?regarde|depuis (?:longtemps|des mois|des annees|le debut)|des heures|toute la (?:nuit|journee|soiree)|a la main", "mérite que personne ne t'a dit"),
        (r"\b(?:ia|intelligence artificielle|logiciel|automatique\w*)\b", "parle de l'outil au lieu de la vidéo"),
        (r"promis\b|garanti\w*|a coup sur|sans aucun doute", "promesse"),
    ),
    "en": (
        (r"hope (?:this|you|all)|just wanted to|reaching out|feel free|let me know if|looking forward|(?:best|kind|warm) regards|cheers", "a phrase everybody writes"),
        (r"quick question|quick (?:note|message)|i (?:wanted|am writing|'m writing) to", "clears its throat before speaking"),
        (r"(?:i |absolutely |really )lov(?:e|ed)\b|(?:huge|big) fan|congrat\w*|well done|kudos", "a compliment"),
        (r"your (?:content|work|energy|talent|style)\b", "a compliment that would fit anybody"),
        (r"\b(?:amazing|incredible|awesome|insane|brilliant|fantastic|hilarious|powerful|captivating|authentic|epic|killer|gem|gold)\b", "an adjective that flatters instead of telling"),
        (r"deserves? (?:to|more|a)|perfect for|(?:the|exactly the) kind of|has potential|made for", "explains why the moment is good instead of telling it"),
        (r"\b(?:boost\w*|viral\w*|blow up|visibility|audience|algorithm\w*|engagement|community|reach more|exposure)\b", "a salesman's word"),
        (r"\b(?:opportunit\w*|collab\w*|partnership\w*|services?|solution\w*|for free|free of charge|no strings)\b", "a salesman's word"),
        (r"(?:hop|jump|get) on a|a (?:quick |short )?call\b|schedule a|your availability", "asks for a meeting, it is far too early"),
        (r"(?:came|stumbled) (?:across|upon|on)|made me (?:laugh|smile|cry)|cracked me up|my favou?rite", "a feeling nobody told you about"),
        (r"i(?:'ve| have) (?:been )?(?:follow|watch)\w*|for (?:years|months|ages)|hours|all night|by hand", "a merit nobody told you about"),
        (r"\b(?:ai|a\.i\.|software|automated|automatically)\b", "talks about the tool instead of the video"),
        (r"i promise|guarantee\w*|for sure", "a promise"),
    ),
}

# Said by whoever writes, these are merits nobody told us of. In a video they are things that
# happen: drones that fly all day, a meeting that goes wrong. Forgiven when the video says them.
LIVED = frozenset(
    (
        "mérite que personne ne t'a dit",
        "demande un rendez-vous, on n'en est pas là",
        "a merit nobody told you about",
        "asks for a meeting, it is far too early",
    )
)
