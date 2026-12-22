import { formatLength } from "@/lib/i18n/format";
import { reasonInline, reasonLabel, type ReasonCode } from "./reasons";
import type { BlockReason, Campaign, Channel, Clip } from "./types";

/**
 * Every word of the agency screens, in one place: easier to read aloud, to test
 * and to move into lib/i18n/messages when these screens are wired to the API.
 * A verb and a number first; "clip", "vidéo", "campagne", never a system word.
 */
const many = (count: number, one: string, other: string) => `${count}\u00a0${count > 1 ? other : one}`;
export const clips = (count: number) => many(count, "clip", "clips");

/** "4 min", "50 s": how long it takes to watch. */
export const watchTime = (list: Clip[]) => formatLength(list.reduce((sum, clip) => sum + clip.seconds, 0));

/** 1 246, with a space people can see: the font draws the narrow one almost shut. */
export const number = (value: number) => value.toLocaleString("fr-FR").replace(/\u202f/g, "\u00a0");

export const campaignLabel = (campaign: Campaign) =>
  campaign.name ? `${campaign.client}, ${campaign.name}` : campaign.client;

/** "de Nolwa", "d'Anaïs", "de Yasmine"; "que Gaspard", "qu'Itziar". */
const elides = (name: string) => /^([aeiouàâéèêîïôû]|h[eéèou]|y[^aeiou])/i.test(name);
const of = (name: string) => (elides(name) ? `d’${name}` : `de ${name}`);
const that = (name: string) => (elides(name) ? `qu’${name}` : `que ${name}`);

const REASONS: Record<BlockReason, string> = {
  private: "Elle est privée sur YouTube.",
  deleted: "Elle n’existe plus sur YouTube.",
  too_long: "Elle dure plus d’une heure.",
};

const ANSWERS: Record<Channel, string> = {
  whatsapp: "dans WhatsApp",
  email: "par e-mail",
  copy: "dans ta conversation",
};

/** "À 0:12, c'est 2 300 €": the second the client is talking about, when they gave one. */
export const momentIn = (text: string) => {
  const found = /(\d{1,2}):(\d{2})/.exec(text);
  return found ? Number(found[1]) * 60 + Number(found[2]) : null;
};

/** The client's ready-made answers: they say what they saw, never how to cut. */
const WORD = "Erreur de texte";
/** What the API receives for a clip the client does not want: it has no answer of its own for it. */
export const REFUSAL = "Clip refusé";
/** The one request there is nothing to correct for: the clip leaves. */
export const isRefusal = (text: string) => text.startsWith(REFUSAL);
/** Corrected outside ClipFactory and handed back: the file kept here is still the first version. */
export const isReturned = (clip: Clip) => clip.state === "delivered" && Boolean(clip.note);

export const copy = {
  nav: {
    label: "Navigation",
    todo: "À faire",
    campaigns: "Campagnes",
    launch: "Clipper une vidéo",
    waiting: (count: number) => many(count, "chose à faire", "choses à faire"),
    open: "Ouvrir le menu",
    close: "Fermer le menu",
    toggle: "Afficher ou masquer la barre latérale",
    crumbs: "Fil d’Ariane",
    signOut: "Se déconnecter",
    undo: "Annuler",
  },
  todo: {
    title: "À faire",
    meta: (count: number) =>
      count === 1 ? "Une seule chose t’attend." : `${count} choses t’attendent, d’abord ce qui coince avec un client.`,
    changes: {
      title: (c: Campaign, list: Clip[]) => {
        const refused = list.filter((clip) => isRefusal(clip.note?.text ?? "")).length;
        const asked = list.length - refused;
        const words = [
          asked ? `demande ${many(asked, "retouche", "retouches")}` : null,
          refused ? `refuse ${clips(refused)}` : null,
        ];
        return `${c.contact.first} ${words.filter(Boolean).join(" et ")}`;
      },
      action: (list: Clip[]) => {
        const refused = list.every((clip) => isRefusal(clip.note?.text ?? ""));
        if (refused) return list.length > 1 ? "Voir les clips refusés" : "Voir le clip refusé";
        return list.length > 1 ? "Voir les retouches" : "Voir la retouche";
      },
    },
    deliver: {
      title: (c: Campaign, count: number) => `${c.contact.first} a validé ${clips(count)}`,
      action: "Télécharger",
      busy: "Préparation du fichier",
      done: (c: Campaign, count: number) =>
        `${clips(count)} ${count > 1 ? "téléchargés" : "téléchargé"} pour ${c.contact.first}.`,
    },
    blocked: {
      title: (c: Campaign) => `La vidéo ${of(c.contact.first)} est bloquée`,
      detail: (reason: BlockReason) => `${REASONS[reason]} Aucun crédit utilisé.`,
      /** Only the owner of a private video can open it; otherwise another link is the way out. */
      action: (c: Campaign, reason: BlockReason) =>
        reason === "private" ? `Écrire à ${c.contact.first}` : "Coller un autre lien",
    },
    triage: {
      title: (c: Campaign, count: number, started: boolean) =>
        `${clips(count)} ${started ? "encore à trier" : "à trier"} pour ${c.contact.first}`,
      detail: (time: string, done: number) => (done ? `${done} déjà triés, ${time} à regarder` : `${time} à regarder`),
      action: (started: boolean) => (started ? "Continuer le tri" : "Trier"),
    },
    send: {
      title: (c: Campaign, count: number) => `${clips(count)} à envoyer à ${c.contact.first}`,
      /** `more`: the sort goes on. Both ways are fine, and it says so. */
      detail: (count: number, more: boolean) =>
        more
          ? `${count > 1 ? "gardés" : "gardé"} : tout de suite, ou à la fin du tri`
          : count > 1
            ? "gardés, prêts à partir"
            : "gardé, prêt à partir",
      action: "Préparer l’envoi",
    },
    silent: {
      title: (c: Campaign, days: number) => `${c.contact.first} n’a pas répondu depuis ${days} jours`,
      detail: (count: number) => `${clips(count)} à valider`,
      action: "Préparer la relance",
    },
    moving: {
      title: "Ça avance sans toi",
      running: (count: number, ready: string) =>
        `${clips(count)} en préparation, ${count > 1 ? "prêts" : "prêt"} vers ${ready}`,
      asked: (c: Campaign) => `${c.contact.first} doit ouvrir sa vidéo sur YouTube`,
      waiting: (c: Campaign, count: number, when: string) => `${c.contact.first} a ${clips(count)} à valider, ${when}`,
    },
    empty: {
      title: "Tout est à jour",
      body: "Rien ne t’attend.",
      moving: (count: number) =>
        count === 1
          ? "Rien ne t’attend. Une campagne avance sans toi et reviendra ici à ton tour."
          : `Rien ne t’attend. ${count} campagnes avancent sans toi et reviendront ici à ton tour.`,
    },
    first: {
      title: "Colle une vidéo, récupère des clips",
      body: "Un podcast, une interview, un live : ClipFactory l’écoute en entier et monte les meilleurs moments en vertical.",
    },
    error: {
      title: "La liste n’a pas pu se charger.",
      body: "Tes clips et tes campagnes sont intacts.",
      action: "Réessayer",
    },
    loading: "Chargement de ta liste",
  },
  launch: {
    title: "Clipper une vidéo",
    link: "Lien YouTube",
    placeholder: "Colle ton lien ici",
    paste: "Coller",
    hint: "Un ou plusieurs liens. Tu valides avant que ça parte.",
    reading: "Lecture du lien",
    remove: (title: string) => `Retirer ${title}`,
    drop: "Retirer",
    minutes: (count: number) => `${count}\u00a0min`,
    who: "Pour",
    whoAsk: "C’est pour qui ?",
    known: "Même chaîne que sa dernière vidéo",
    changeWho: "Changer de client",
    find: "Chercher un client",
    freshOne: (name: string) => (name ? `Nouveau client : ${name}` : "Nouveau client"),
    another: "Ajouter un autre lien",
    editBrief: "Modifier les consignes",
    addBrief: "Écrire des consignes",
    freshName: "Nom du client",
    brief: "Consignes",
    briefNew: "Aucune : ClipFactory garde les moments les plus forts.",
    briefField: "Ce que les clips doivent faire",
    briefPlaceholder: "Ex. : parler aux gens qui veulent reprendre un commerce, sur un ton direct.",
    edit: "Modifier",
    add: "Écrire",
    clips: "Clips",
    /** Three clips cost the same as one: nothing to ask, only something to know. */
    choice: "3 clips par vidéo, c’est le maximum. Tu gardes les bons.",
    cost: (minutes: number, left: number) =>
      `${number(minutes)} crédits pour ${number(minutes)} min de vidéo. Il t’en restera ${number(left)}.`,
    ready: (time: string) => `Prêts vers ${time}.`,
    submit: (count: number) => `Créer ${clips(count)}`,
    /** "En préparation": nothing here may read as sent to the client. */
    launched: (name: string, count: number, ready?: string | null) =>
      `${clips(count)} en préparation pour ${name}${ready ? `, ${count > 1 ? "prêts" : "prêt"} vers ${ready}` : ""}.`,
    /** Nothing to ask the client: only another link gets it going. */
    replace: (reason: BlockReason) => `${REASONS[reason]} Colle un autre lien.`,
    unblock: (c: Campaign) => `La vidéo ${of(c.contact.first)} est privée`,
    ask: (c: Campaign) =>
      `${c.contact.first} doit la passer en « Non répertoriée » sur YouTube. Envoie-lui ce message :`,
    already: "C’est déjà fait ?",
    retry: "Réessayer la vidéo",
    other: "Utiliser un autre lien",
    asked: (c: Campaign) => `Dès que ${c.contact.first} l’a ouverte, réessaie depuis sa campagne.`,
    errors: {
      empty: "Colle un lien YouTube pour commencer.",
      invalid: "Ce n’est pas un lien YouTube. Il commence par youtube.com ou youtu.be.",
      private: "Cette vidéo est privée. Sur YouTube, passe-la en « Non répertoriée », puis colle le lien à nouveau.",
      name: "Donne un nom à ce client.",
      credits: (missing: number) => `Il te manque ${missing} crédits. Retire une vidéo ou passe au plan supérieur.`,
    },
  },
  triage: {
    heading: (c: Campaign) => `Trier les clips : ${c.client}`,
    progress: (index: number, total: number) => `${index} sur ${total}`,
    spoken: (index: number, total: number, kept: number, discarded: number) =>
      `Clip ${index} sur ${total}. ${many(kept, "gardé", "gardés")}, ${many(discarded, "écarté", "écartés")}.`,
    keep: "Garder",
    discard: "Écarter",
    /** The first letter of each button. The arrows move inside the video, as in any editor. */
    keys: { keep: "G", discard: "E" },
    /** With its number: "Gardé" alone reads as the clip on screen. */
    kept: (index: number) => `Clip ${index} gardé`,
    discarded: (index: number) => `Clip ${index} écarté`,
    safe: "Ni supprimé, ni envoyé : tu revois tout à la fin.",
    undo: "Y revenir",
    later: "Finir plus tard",
    keptSoFar: (count: number) => many(count, "gardé", "gardés"),
    saved: (kept: number, left: number) =>
      `Tri enregistré : ${many(kept, "clip gardé", "clips gardés")}, ${left} encore à trier.`,
    sendNow: (count: number) => (count > 1 ? `Envoyer les ${count}` : "Envoyer ce clip"),
    from: (time: string) => `à ${time}`,
    sound: "Activer le son",
    broken: { title: "Ce clip ne se lit pas.", action: "Réessayer" },
    nothing: { title: "Rien à trier ici", body: "Tous les clips de cette campagne sont déjà triés." },
  },
  /** Setting a clip aside, and saying why: one more press, never a sentence to write. */
  reason: {
    ask: "Qu’est-ce qui ne va pas ?",
    more: "Autre raison",
    back: "Retour",
    skip: "Écarter sans raison",
    cancel: "Annuler",
    escape: "Échap",
    /** Under a tile, the picture already says "écarté": only the reason is left to say. */
    short: (code?: ReasonCode) => (code ? reasonLabel(code) : "Sans raison"),
    /** With its number, like "Clip 2 gardé": what was said, and where it goes. */
    said: (index: number, code?: ReasonCode) =>
      code ? `Clip ${index} écarté : ${reasonInline(code)}` : `Clip ${index} écarté`,
    state: (code?: ReasonCode) => (code ? `Écarté : ${reasonInline(code)}` : "Écarté"),
    /** Where a reason goes. The editor is a program; the sentence says what it will do, not how. */
    goes: (c: Campaign) => `Le monteur lit tes raisons avant la prochaine vidéo ${of(c.contact.first)}.`,
  },
  /** Why this clip exists: the editor's sheet, in the words of someone who cuts for a living. */
  why: {
    title: "Pourquoi ce clip",
    sendsTo: (who: string) => `À envoyer à ${who}.`,
    ideas: (dropped: number) =>
      dropped === 0
        ? "Une seule idée testée."
        : `${dropped + 1} idées testées, ${dropped > 1 ? `${dropped} écartées` : "une écartée"}.`,
    kept: "Gardée",
    dropped: (because: string) => `Écartée : ${because}.`,
    clean: "Relu comme un inconnu : rien à reprendre.",
    fixed: (at: string, because: string, fixed: string) =>
      `Relu comme un inconnu : on décrochait à ${at} (${because}). Corrigé : ${fixed}.`,
    cut: (time: string, pictures: number, longest: string) =>
      `${time}, ${pictures} plans, le plus long dure ${longest}.`,
    open: "Voir ses 3 idées",
    openLabel: "Voir les idées du monteur",
    close: "Replier",
    none: "Pas encore de fiche pour ce clip.",
    from: (video: string, time: string) => `${video}, à ${time}`,
    /** What earlier verdicts changed. Only what was really given back to the editor. */
    learnt: "Ce que tes refus ont changé",
    lesson: (count: number, reason: ReasonCode, now: string) =>
      `${count} clips écartés pour « ${reasonInline(reason)} » : depuis, ${now}.`,
  },
  /** The three ways to sort that are being compared. Lab words, gone once one is picked. */
  ways: {
    one: "Un par un",
    sheet: "La planche",
    list: "La liste",
    tally: (kept: number, discarded: number, left: number) =>
      [
        kept ? many(kept, "gardé", "gardés") : null,
        discarded ? many(discarded, "écarté", "écartés") : null,
        left ? `${left} à voir` : null,
      ]
        .filter(Boolean)
        .join(" · "),
    send: (c: Campaign, count: number) => (count > 1 ? `Envoyer les ${count} à ${c.contact.first}` : `Envoyer le clip à ${c.contact.first}`),
    takes: (count: number, length: string) => `${clips(count)} · ${length}`,
    open: "Voir en grand",
    startsShort: "Début",
    endsShort: "Fin",
    position: (index: number, total: number) => `Clip ${index} sur ${total}`,
    back: "Y revenir",
    kept: "Gardé",
  },
  summary: {
    title: (kept: number, total: number) =>
      kept === 0 ? `Aucun clip gardé sur ${total}` : `${clips(kept)} ${kept > 1 ? "gardés" : "gardé"} sur ${total}`,
    partial: (left: number) => `Tu peux déjà les envoyer. Il en reste ${left} à trier.`,
    all: "Il ne reste plus qu’à les envoyer.",
    none: "Rien à envoyer. Garde un clip ci-dessous, ou clippe une autre vidéo.",
    open: "Ouvre un clip pour le revoir ou l’écarter.",
    seeDiscarded: (count: number) => (count > 1 ? `Voir les ${count} écartés` : "Voir le clip écarté"),
    discarded: (count: number) => `${count} ${count > 1 ? "écartés" : "écarté"}`,
    discardedHint: (c: Campaign) => `${c.contact.first} ne les verra pas.`,
    keep: "Garder",
    drop: "Écarter ce clip",
    keptLabel: "Clips gardés",
  },
  send: {
    title: (c: Campaign) => `Envoyer à ${c.contact.first}`,
    nudge: (c: Campaign) => `Relancer ${c.contact.first}`,
    fixed: (c: Campaign, count: number) =>
      count > 1
        ? `Renvoyer ${count} clips corrigés à ${c.contact.first}`
        : `Renvoyer le clip corrigé à ${c.contact.first}`,
    message: "Ton message",
    text: {
      /** `more`: the sort is not over, other clips will follow. */
      first: (c: Campaign, count: number, time: string, more = false) =>
        count > 1
          ? `Salut ${c.contact.first} ! ${more ? `Voici ${count} premiers clips, la suite arrive.` : `Tes ${clips(count)} sont prêts.`} Tu me dis lesquels sont bons, et ce qu’il faut changer ? Tu réponds directement sur la page : ${time}, sans compte à créer.`
          : `Salut ${c.contact.first} ! ${more ? "Voici un premier clip, la suite arrive." : "Ton clip est prêt."} Tu me dis s’il est bon, ou ce qu’il faut changer ? Tu réponds directement sur la page : ${time}, sans compte à créer.`,
      again: (c: Campaign, count: number, time: string) =>
        `Salut ${c.contact.first}, tu as pu regarder ${count > 1 ? `les ${clips(count)}` : "le clip"} ? Ça prend ${time}, sans compte à créer, et tu réponds directement sur la page.`,
      fixed: (c: Campaign, count: number) =>
        `Salut ${c.contact.first}, c’est corrigé : voici ${count > 1 ? `les ${clips(count)}` : "le clip"}. Tu me dis si c’est bon ?`,
      unlock: (c: Campaign) =>
        `Salut ${c.contact.first}, ta dernière vidéo est privée sur YouTube, je ne peux pas la clipper. Tu peux la passer en « Non répertoriée » ? Elle restera invisible sur ta chaîne.`,
    },
    /** The app adds the link to the message, and says so. It cannot add the corrected files: it says that too. */
    link: (count: number) => (count > 1 ? `Lien vers les ${clips(count)}` : "Lien vers le clip"),
    linkHint: "Ajouté au message, valable 14 jours",
    preview: "Aperçu",
    previewLabel: (c: Campaign) => `Voir ce ${that(c.contact.first)} va voir`,
    files: (count: number) =>
      count > 1
        ? "Tes clips corrigés ne partent pas tout seuls : tu les ajouteras au message."
        : "Ton clip corrigé ne part pas tout seul : tu l’ajouteras au message.",
    by: "Envoyer par",
    open: { whatsapp: "Ouvrir WhatsApp", email: "Ouvrir l’e-mail", copy: "Copier le message" },
    short: { whatsapp: "WhatsApp", email: "E-mail", copy: "Copier le message" },
    /** The rest happens in another app: what is left to do there, step by step, then a yes. */
    then: { whatsapp: "Dans WhatsApp", email: "Dans ton e-mail", copy: "Message copié" },
    steps: {
      whatsapp: (c: Campaign) => [`Choisis ${c.contact.first}`],
      email: (c: Campaign) => [`Ajoute l’adresse ${of(c.contact.first)}`],
      copy: (c: Campaign) => [`Colle-le dans ta conversation avec ${c.contact.first}`],
    },
    addFiles: (count: number) => (count > 1 ? `Ajoute tes ${count} clips corrigés` : "Ajoute ton clip corrigé"),
    press: "Appuie sur Envoyer",
    thenBody: "Rien n’est encore parti. Reviens ici ensuite : d’ici là, ça reste dans À faire.",
    sent: "J’ai envoyé le message",
    /** The way back, in the words of the button before it. */
    notSent: "Je ne l’ai pas envoyé",
    reopen: { whatsapp: "Rouvrir WhatsApp", email: "Rouvrir l’e-mail", copy: "Copier à nouveau" },
    rewrite: "Modifier le message",
    refused: "La copie est bloquée ici. Sélectionne le message et copie-le toi-même.",
    done: (c: Campaign) => `C’est envoyé à ${c.contact.first}`,
    doneBody: "Sa réponse arrivera dans À faire.",
    nudged: (c: Campaign) => `Relance envoyée à ${c.contact.first}.`,
    subject: (count: number) => `${clips(count)} à valider`,
  },
  next: { label: "Ensuite", back: "Revenir à la liste", clear: "Rien d’autre ne t’attend." },
  campaign: {
    launch: "Clipper une vidéo",
    contact: (c: Campaign) => `Contact : ${c.contact.full}`,
    said: (c: Campaign, when: string) => `${c.contact.first}, ${when}`,
    /** ClipFactory does not edit a clip yet: said before the work starts, not after. */
    how: (c: Campaign, count: number, fetched: boolean) => {
      const them = count > 1 ? "les" : "le";
      const fix = `corrige-${them} dans ton logiciel de montage, puis renvoie-${them} à ${c.contact.first}.`;
      if (!fetched) return `Télécharge-${them} (vidéo et sous-titres .srt), ${fix}`;
      return `${count > 1 ? "Ils sont" : "Il est"} dans tes téléchargements : ${fix}`;
    },
    refused: (c: Campaign) => `${c.contact.first} n’en veut pas : retire-le, il quittera sa page.`,
    watch: (time: string | null) => (time ? `Regarder vers ${time}` : "Regarder"),
    /** The long video, at the second this clip starts: where a cut or a missing word is found. */
    source: (time: string) => `Vidéo d’origine à ${time}`,
    download: "Télécharger",
    downloadAll: (count: number) => (count > 1 ? `Télécharger les ${clips(count)}` : "Télécharger le clip"),
    downloadAgain: "Télécharger à nouveau",
    giveBack: "Préparer l’envoi",
    /** The files left by another app: that is where the answer will come. */
    returned: (c: Campaign, count: number, channel: Channel | null) =>
      `${clips(count)} ${count > 1 ? "renvoyés" : "renvoyé"}. ${c.contact.first} te répondra ${ANSWERS[channel ?? "copy"]}.`,
    elsewhere: "La version corrigée est dans tes fichiers, pas dans ClipFactory.",
    downloadFirst: "Télécharger la première version",
    withdraw: "Retirer ce clip",
    withdrawn: (c: Campaign) => `Clip retiré de la page ${of(c.contact.first)}.`,
    clips: "Clips",
    more: (count: number) => `Afficher ${count} clips de plus`,
    filters: {
      all: "Tous",
      new: "À trier",
      kept: "Gardés",
      sent: "Chez le client",
      changes: "À retoucher",
      approved: "Validés",
      delivered: "Téléchargés",
      returned: "Renvoyés",
      discarded: "Écartés",
    },
    state: {
      new: "À trier",
      kept: "Gardé",
      discarded: "Écarté",
      sent: "Chez le client",
      approved: "Validé",
      changes: "À retoucher",
      delivered: "Téléchargé",
      returned: "Renvoyé",
    },
    columns: { clip: "Clip", state: "Où il en est", video: "Vidéo", length: "Durée" },
    none: {
      title: "Pas encore de clip",
      body: "Colle le lien d’une vidéo : les clips arrivent ici, puis dans À faire.",
    },
    quiet: "Rien ne t’attend sur cette campagne.",
  },
  campaigns: {
    title: "Campagnes",
    meta: (count: number) => many(count, "campagne", "campagnes"),
    columns: { campaign: "Campagne", next: "Prochaine étape", clips: "Clips", activity: "Activité" },
    quiet: "Rien à faire",
    none: { title: "Pas encore de campagne", body: "Colle le lien d’une vidéo : la campagne se crée toute seule." },
  },
  /** The client's page never says "tu" or "vous": the agency knows its client, we do not. */
  client: {
    title: (count: number) => `${clips(count)} à valider`,
    how: (count: number) =>
      `${count > 1 ? "Pour chaque clip, une réponse" : "Une réponse"} : c’est bon, à retoucher, ou refusé.`,
    name: "Prénom",
    nameHint: "Quelqu’un d’autre peut répondre : il suffit de changer le prénom.",
    nameError: "Il manque un prénom.",
    start: (count: number) => (count > 1 ? "Voir les clips" : "Voir le clip"),
    resume: (index: number) => `Reprendre au clip ${index}`,
    footnote: (time: string) => `${time} à regarder, en une ou plusieurs fois, sans compte.`,
    /** The name in the address bar is not the agency's: said next to the agency's name. */
    host: "avec ClipFactory",
    trial: "Aperçu : ici, les réponses ne comptent pas.",
    yes: "C’est bon",
    change: "À retoucher",
    refuse: "Refuser",
    /** Said back once the answer is in. */
    got: { yes: "Validé", change: "Retouche envoyée", refuse: "Clip refusé" },
    /** Under the next clip: with its number, or it reads as the clip on screen. */
    said: {
      yes: (index: number) => `Clip ${index} validé`,
      change: (index: number) => `Clip ${index} : retouche envoyée`,
      refuse: (index: number) => `Clip ${index} refusé`,
    },
    titleLabel: "Titre",
    changeTitle: "Qu’est-ce qui ne va pas ?",
    quick: ["Le début est coupé", "La fin est coupée", WORD, "C’est trop long"],
    /** The one answer that says nothing on its own. */
    word: WORD,
    /** What a precision looks like, once the reason is picked. */
    example: "Ex. : une seconde de plus suffit.",
    wordLabel: "Quel mot, et par quoi le remplacer ?",
    wordPlaceholder: "Ex. : 2 300 € au lieu de 3 200 €.",
    wordError: "Il manque le mot à corriger.",
    comment: "Une précision, si besoin",
    commentPlaceholder: "Ex. : le prix a changé depuis.",
    commentError: "Il manque une raison, ou quelques mots.",
    submit: "Envoyer la demande",
    cancel: "Annuler",
    back: "Y revenir",
    given: (answer: string) => `Réponse actuelle : ${answer.toLocaleLowerCase("fr")}`,
    /** Out of a clip reopened on purpose, the answer left as it is. */
    leave: { end: "Retour à la liste", next: "Revenir au clip en cours" },
    editing: (index: number) => `Réponse au clip ${index}`,
    end: { thanks: "Merci", over: "c’est tout." },
    endBody: (agency: string, asked: number, refused: number) =>
      [
        asked === 0
          ? `${agency} a tout reçu.`
          : `${agency} a tout reçu et enverra ${asked > 1 ? "les clips corrigés" : "le clip corrigé"} dans un prochain message.`,
        refused === 0 ? null : refused > 1 ? "Les clips refusés sont mis de côté." : "Le clip refusé est mis de côté.",
        "Cette page peut être fermée.",
      ]
        .filter(Boolean)
        .join(" "),
    approved: (count: number) => many(count, "clip validé", "clips validés"),
    asked: (count: number) => many(count, "retouche demandée", "retouches demandées"),
    refused: (count: number) => many(count, "clip refusé", "clips refusés"),
    edit: "Changer",
    expired: { title: "Ce lien n’est plus valable", body: (agency: string) => `${agency} peut en envoyer un nouveau.` },
    failed: "La réponse n’est pas partie, la connexion a coupé. Un nouvel essai suffit en général.",
  },
  error: { retry: "Réessayer" },
} as const;
