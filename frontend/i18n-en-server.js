"use strict";
// English for the messages written by the server (API errors, job errors).
// Shown through tServer(): exact sentences first, then patterns for the ones
// with a variable part. Keep in sync with the French strings of backend/vlo.
i18nRegister("en", {
  // access
  "indisponible": "unavailable",
  "un mot de passe existe déjà": "a password already exists",
  "mot de passe incorrect": "wrong password",
  "authentification requise": "sign-in required",
  "mot de passe actuel incorrect": "wrong current password",
  // preview
  "aperçu disponible seulement avant validation": "the preview is only available before confirmation",
  "fichiers de travail introuvables": "work files not found",
  "piste de sous-titres inconnue": "unknown subtitle track",
  "piste audio inconnue": "unknown audio track",
  "aucune image à cet instant": "no picture at this position",
  "ffmpeg a mis trop de temps": "ffmpeg took too long",
  // settings
  "La validation automatique a besoin de la corbeille (au moins 1 jour).": "Automatic confirmation needs the trash (at least 1 day).",
  "Sous Linux, ffmpeg vient du système : mets-le à jour avec ton gestionnaire de paquets.": "On Linux, ffmpeg comes from the system: update it with your package manager.",
  "Un encodage est en cours ; impossible de mettre à jour ffmpeg maintenant.": "An encode is running; ffmpeg cannot be updated right now.",
  "Archive ffmpeg inattendue (binaires introuvables).": "Unexpected ffmpeg archive (binaries not found).",
  "Archive ffmpeg corrompue.": "Corrupted ffmpeg archive.",
  "Le build ffmpeg téléchargé ne contient pas libx265/libsvtav1.": "The downloaded ffmpeg build lacks libx265/libsvtav1.",
  // scan
  "ce dossier est déjà en cours de scan": "this folder is already being scanned",
  // queue
  "aucun original en corbeille pour ce job": "no original in the trash for this job",
  "cet original n'est plus dans la corbeille": "this original is no longer in the trash",
  "l'original n'est plus dans la corbeille": "the original is no longer in the trash",
  "seul un job en attente ou en cours peut être arrêté": "only a waiting or running job can be stopped",
  "seul un job arrêté, annulé ou en échec peut être relancé": "only a stopped, cancelled or failed job can be retried",
  "ce fichier a déjà été réencodé": "this file has already been re-encoded",
  "fichier source introuvable": "source file not found",
  "seul un encodage en cours peut être mis en pause": "only a running encode can be paused",
  "impossible de mettre l'encodage en pause": "could not pause the encode",
  "ce job n'est pas en pause": "this job is not paused",
  "impossible de reprendre l'encodage": "could not resume the encode",
  "l'original a changé pendant la copie (Radarr/Sonarr ?) : réessaie": "the original changed during the copy (Radarr/Sonarr?): try again",
  "copie locale incomplète (connexion au NAS interrompue ?)": "incomplete local copy (connection to the NAS lost?)",
  "l'original a disparu depuis l'encodage": "the original has disappeared since the encode",
  "l'original a été modifié depuis l'encodage (remplacé par Radarr/Sonarr ?) : rien n'a été touché, relance l'encodage sur la nouvelle version": "the original was modified since the encode (replaced by Radarr/Sonarr?): nothing was touched, encode the new version again",
  "la copie vers le NAS est corrompue (vérification échouée)": "the copy to the NAS is corrupted (verification failed)",
  "Remplacement interrompu et sortie locale perdue.": "Replacement interrupted and local output lost.",
  // exclusion reasons
  "exclu manuellement": "excluded by you",
  "aucun gain au dernier encodage": "no gain at the last encode",
});
i18nRegisterPatterns("en", [
  [/^trop d'essais, réessaie dans (\d+) s$/, "too many attempts, try again in $1 s"],
  [/^mot de passe trop court \((\d+) caractères minimum\)$/, "password too short ($1 characters minimum)"],
  [/^restauration impossible : (.*)$/s, "could not restore: $1"],
  [/^répertoire de travail invalide: (.*)$/s, "invalid work folder: $1"],
  [/^Téléchargement de ffmpeg impossible : (.*)$/s, "Could not download ffmpeg: $1"],
  [/^ffmpeg introuvable : (.*)$/s, "ffmpeg not found: $1"],
  [/^Remplacement impossible, rien n'a été modifié : (.*)$/s, "Could not replace, nothing was changed: $1"],
  [/^Remplacement impossible : (.*)$/s, "Could not replace: $1"],
  [/^Remplacement interrompu : l'original est en corbeille \((.*)\)$/s, "Replacement interrupted: the original is in the trash ($1)"],
  [/^« (.*) » existe déjà à côté de l'original$/s, "“$1” already exists next to the original"],
  [/^« (.*) » existe déjà : restauration annulée$/s, "“$1” already exists: restore cancelled"],
  // Errors are stored as "ExceptionName: message".
  [/^([A-Za-z]+(?:Error|Exception)): (.*)$/s, "$1: $2"],
]);
