import { formatLength } from "@/lib/i18n/format";
import type { BlockReason, Campaign, Clip } from "./types";

/**
 * Every word of the agency screens, in one place: easier to read aloud, to test
 * and to move into lib/i18n/messages when these screens are wired to the API.
 * A verb and a number first; "clip", "vidéo", "campagne", never a system word.
 */
const many = (count: number, one: string, other: string) => `${count}\u00a0${count > 1 ? other : one}`;
export const clips = (count: number) => many(count, "clip", "clips");
const videos = (count: number) => many(count, "vidéo", "vidéos");

/** "4 min", "50 s": how long it takes to watch. */
export const watchTime = (list: Clip[]) => formatLength(list.reduce((sum, clip) => sum + clip.seconds, 0));

/** 1 246, with a space people can see: the font draws the narrow one almost shut. */
export const number = (value: number) => value.toLocaleString("fr-FR").replace(/\u202f/g, "\u00a0");

export const campaignLabel = (campaign: Campaign) =>
  campaign.name ? `${campaign.client}, ${campaign.name}` : campaign.client;

/** "de Nolwa", "d’Anaïs", "de Yasmine"; "que Gaspard", "qu’Itziar". */
const elides = (name: string) => /^([aeiouàâéèêîïôû]|h[eéèou]|y[^aeiou])/i.test(name);
const of = (name: string) => (elides(name) ? `d’${name}` : `de ${name}`);
const that = (name: string) => (elides(name) ? `qu’${name}` : `que ${name}`);

const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

const REASONS: Record<BlockReason, { short: string; fix: string }> = {
  private: {
    short: "Elle est privée sur YouTube.",
    fix: "Sur YouTube, passe-la en « Non répertoriée », puis réessaie. Ou colle un autre lien.",
  },
  deleted: { short: "Elle n’existe plus sur YouTube.", fix: "Colle un autre lien." },
  too_long: { short: "Elle dure plus d’une heure.", fix: "Colle une vidéo de 60 min au plus." },
};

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
  },
  todo: {
    title: "À faire",
    meta: (count: number) =>
      count === 1 ? "Une seule chose t’attend." : `${count} choses t’attendent, la plus pressée en premier.`,
    changes: {
      title: (c: Campaign, count: number) => `${c.contact.first} demande ${many(count, "retouche", "retouches")}`,
      action: (count: number) => (count > 1 ? "Voir les retouches" : "Voir la retouche"),
    },
    deliver: {
      title: (c: Campaign, count: number) => `${c.contact.first} a validé ${clips(count)}`,
      action: "Télécharger",
      busy: "Préparation du fichier",
      done: (c: Campaign, count: number) => `${sentence(clips(count))} téléchargés pour ${c.contact.first}.`,
    },
    blocked: {
      title: (c: Campaign) => `La vidéo ${of(c.contact.first)} est bloquée`,
      detail: (reason: BlockReason) => `${REASONS[reason].short} Aucun crédit utilisé.`,
      action: "Débloquer",
    },
    triage: {
      title: (count: number, started: boolean) =>
        started ? `${clips(count)} encore à trier` : `${clips(count)} à trier`,
      detail: (time: string, done: number) => (done ? `${done} déjà triés` : `${time} à regarder`),
      action: (started: boolean) => (started ? "Reprendre" : "Trier"),
    },
    send: {
      title: (c: Campaign, count: number) => `${sentence(clips(count))} à envoyer à ${c.contact.first}`,
      action: "Envoyer",
    },
    silent: {
      title: (c: Campaign, days: number) => `${c.contact.first} n’a pas répondu depuis ${days} jours`,
      detail: (count: number) => `${clips(count)} à valider`,
      action: "Relancer",
    },
    moving: {
      title: "Ça avance sans toi",
      running: (count: number, ready: string) => `${clips(count)} en préparation, prêts vers ${ready}`,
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
    placeholder: "https://www.youtube.com/watch?v=…",
    hint: "Plusieurs vidéos ? Colle tous les liens d’un coup.",
    reading: "Lecture du lien",
    remove: (title: string) => `Retirer ${title}`,
    drop: "Retirer",
    minutes: (count: number) => `${count}\u00a0min`,
    who: "Pour",
    whoAsk: "C’est pour qui ?",
    known: "Même chaîne que sa dernière vidéo",
    change: "Changer",
    find: "Chercher un client",
    freshOne: (name: string) => (name ? `Nouveau client : ${name}` : "Nouveau client"),
    another: "Ajouter un autre lien",
    changeVideo: "Changer de vidéo",
    changeWho: "Changer de client",
    editBrief: "Modifier le brief",
    addBrief: "Ajouter un brief",
    changeCount: "Changer le nombre de clips",
    freshName: "Nom du client",
    brief: "Brief",
    briefNew: "Pas encore de brief : ClipFactory garde les moments les plus forts.",
    briefField: "Ce que les clips doivent faire",
    briefPlaceholder: "Ex. : parler aux gens qui veulent reprendre un commerce, sur un ton direct.",
    edit: "Modifier",
    add: "Ajouter",
    count: "Clips",
    perVideo: "Clips par vidéo",
    counted: (perVideo: number, sources: number) =>
      sources > 1
        ? `${perVideo} par vidéo`
        : perVideo === 1
          ? "1, le meilleur moment"
          : `${perVideo}, les meilleurs moments`,
    cost: (minutes: number, left: number) => `${number(minutes)} crédits, il t’en restera ${number(left)}.`,
    submit: (count: number) => `Créer ${clips(count)}`,
    submitEmpty: "Créer les clips",
    launched: (name: string, count: number) => `C’est parti : ${clips(count)} pour ${name}.`,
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
      who: "Choisis pour qui sont ces clips.",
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
    kept: "Gardé",
    discarded: "Écarté",
    undo: "Annuler",
    later: "Finir plus tard",
    saved: (left: number) => `Ton tri est enregistré. Il te reste ${clips(left)} à trier.`,
    from: (time: string) => `à ${time}`,
    keys: { no: "écarter", yes: "garder", undo: "annuler" },
    broken: { title: "Ce clip ne se lit pas.", action: "Réessayer" },
    nothing: { title: "Rien à trier ici", body: "Tous les clips de cette campagne sont déjà triés." },
  },
  summary: {
    title: (kept: number, total: number) =>
      kept === 0 ? `Aucun clip gardé sur ${total}` : `${clips(kept)} ${kept > 1 ? "gardés" : "gardé"} sur ${total}`,
    partial: (left: number) => `Tu peux déjà les envoyer. Il en reste ${left} à trier.`,
    all: "Il ne reste plus qu’à les envoyer.",
    none: "Rien à envoyer. Reprends un clip ci-dessous, ou clippe une autre vidéo.",
    discarded: (count: number) => `${count} ${count > 1 ? "écartés" : "écarté"}`,
    discardedHint: "Le client ne les verra pas.",
    takeBack: "Reprendre",
    drop: "Écarter ce clip",
    keptLabel: "Clips gardés",
  },
  send: {
    title: (c: Campaign) => `Envoyer à ${c.contact.first}`,
    nudge: (c: Campaign) => `Relancer ${c.contact.first}`,
    how: (c: Campaign) => `${c.contact.first} regarde et répond depuis le lien, sans créer de compte.`,
    message: "Ton message",
    first: (c: Campaign, count: number, time: string) =>
      `Salut ${c.contact.first} ! ${count > 1 ? `Tes ${clips(count)} sont prêts. Tu me dis lesquels sont bons, et ce qu’il faut changer` : "Ton clip est prêt. Tu me dis s’il est bon, ou ce qu’il faut changer"} ? Ça prend ${time} :`,
    again: (c: Campaign, count: number, time: string) =>
      `Salut ${c.contact.first}, tu as pu regarder ${count > 1 ? `les ${clips(count)}` : "le clip"} ? Ça prend ${time}, tu réponds directement ici :`,
    unlock: (c: Campaign) =>
      `Salut ${c.contact.first}, ta dernière vidéo est privée sur YouTube, je ne peux pas la clipper. Tu peux la passer en « Non répertoriée » ? Elle restera invisible sur ta chaîne.`,
    via: (label: string) =>
      label === "Copier" ? "Copier le message" : label === "WhatsApp" ? "Envoyer par WhatsApp" : "Envoyer par e-mail",
    whatsapp: "WhatsApp",
    email: "E-mail",
    copy: "Copier",
    by: "Envoyer par",
    options: "Options du lien",
    download: (c: Campaign) => `${c.contact.first} peut télécharger les clips`,
    valid: "Lien valable 14 jours",
    copied: "Message copié. Colle-le où tu parles avec ton client.",
    opened: { whatsapp: "WhatsApp s’est ouvert avec ton message.", email: "Ton e-mail est prêt à partir." },
    sent: (c: Campaign) => `La réponse ${of(c.contact.first)} arrivera dans À faire.`,
    see: (c: Campaign) => `Voir ce ${that(c.contact.first)} va voir`,
    subject: (count: number) => `${clips(count)} à valider`,
  },
  next: { label: "Ensuite", back: "Revenir à la liste", clear: "Rien d’autre ne t’attend." },
  campaign: {
    launch: "Clipper une vidéo",
    contact: (c: Campaign) => `Contact : ${c.contact.full}`,
    said: (c: Campaign, when: string) => `${c.contact.first}, ${when}`,
    toFix: "pour corriger",
    fetched: "Téléchargé",
    download: "Télécharger",
    settle: "C’est réglé",
    settled: (c: Campaign) => `C’est noté. Envoie le clip corrigé à ${c.contact.first} là où vous vous parlez.`,
    clips: "Clips",
    more: (count: number) => `Afficher ${count} clips de plus`,
    filters: {
      all: "Tous",
      new: "À trier",
      kept: "Gardés",
      sent: "Chez le client",
      changes: "À retoucher",
      approved: "Validés",
      delivered: "Livrés",
      discarded: "Écartés",
    },
    state: {
      new: "À trier",
      kept: "Gardé",
      discarded: "Écarté",
      sent: "Chez le client",
      approved: "Validé",
      changes: "À retoucher",
      delivered: "Livré",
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
      count > 1 ? "Pour chaque clip : oui, ou ce qu’il faut changer." : "Oui, ou ce qu’il faut changer.",
    name: "Prénom",
    nameHint: (agency: string) => `Pour que ${agency} sache qui répond.`,
    nameError: "Il manque un prénom.",
    start: (count: number) => (count > 1 ? "Voir les clips" : "Voir le clip"),
    resume: (index: number) => `Reprendre au clip ${index}`,
    footnote: (time: string) => `${time}, sans créer de compte.`,
    yes: "C’est bon",
    change: "À retoucher",
    changeTitle: "Qu’est-ce qu’il faut changer ?",
    quick: ["Commencer plus tôt", "Couper plus tard", "Corriger un mot", "Retirer ce clip"],
    /** The one answer that says nothing on its own. */
    word: "Corriger un mot",
    wordLabel: "Quel mot, et par quoi le remplacer ?",
    wordPlaceholder: "Ex. : à 0:12, 2 300 € au lieu de 3 200 €.",
    wordError: "Il manque le mot à corriger.",
    comment: "En quelques mots",
    commentPlaceholder: "Ex. : à 0:12, le prix est faux.",
    commentError: "Il manque une raison, ou quelques mots.",
    submit: "Envoyer la demande",
    cancel: "Retour",
    back: "Clip précédent",
    given: (answer: string) => `Réponse actuelle : ${answer.toLocaleLowerCase("fr")}`,
    end: { thanks: "Merci", over: "c’est tout." },
    endBody: (agency: string) => `${agency} a reçu les réponses. Cette page peut être fermée.`,
    approved: (count: number) => many(count, "clip validé", "clips validés"),
    asked: (count: number) => many(count, "retouche demandée", "retouches demandées"),
    edit: "Changer la réponse",
    editShort: "Changer",
    expired: { title: "Ce lien n’est plus valable", body: (agency: string) => `${agency} peut en envoyer un nouveau.` },
    failed: "La réponse n’est pas partie, la connexion a coupé. Un nouvel essai suffit en général.",
  },
  error: { retry: "Réessayer" },
} as const;

export { videos };
