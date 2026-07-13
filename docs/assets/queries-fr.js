/* =============================================================================
 * queries-fr.js — French overlay for the RA/Fraud/Lab query library.
 * Loaded AFTER queries.js; merges French title/note/expect (by id) onto the
 * existing objects so renderQueries shows them under the FR toggle. Does not
 * touch queries.js (the verified SQL source of truth).
 * ========================================================================== */
(function (g) {
  "use strict";
  const FR = {
    // ---- Revenue Assurance ----
    "ra-reconcile": { title: "Réconciliation de période (total de contrôle)",
      note: "Le point de départ RA : combien de recharges et quel montant par heure. Rapprochez-le des totaux du système de facturation — tout écart est une fuite.",
      expect: "3 heures (23,00,01) ; ~619 160 DJF au total sur 992 recharges." },
    "ra-by-channel": { title: "Revenu par canal (fuite d'attribution)",
      note: "Chaque montant doit être rattachable à un canal. Les lignes sans canal sont un revenu non attribuable — un écart d'assurance classique.",
      expect: "Evatis ~351 500 DJF ; un compartiment « (unattributed) » d'~170 160 DJF (28 % du revenu)." },
    "ra-unattributed": { title: "Enregistrements non attribués / non facturables (montant à risque)",
      note: "Chiffrer la fuite : enregistrements sans le canal qui devrait les porter. Ici, ces 330 enregistrements manquent aussi de numéro de compte et de type de voucher.",
      expect: "330 enregistrements, ~170 160 DJF à risque (33 % des enregistrements)." },
    "ra-sequence": { title: "Continuité de séquence — contrôle d'enregistrements perdus",
      note: "Chaque fichier numérote ses enregistrements. Un trou signifie un enregistrement perdu = revenu non collecté. IMPORTANT : rapprochez sur TOUS les types (vue air), pas un sous-ensemble.",
      expect: "0 trou, 1 558 contigus — collecte propre (bon résultat de contrôle)." },
    "ra-duplicates": { title: "Événements de charge en double (contrôle double-crédit)",
      note: "Même abonné, même montant et même instant apparaissant deux fois = CDR rejoué, client crédité deux fois. Devrait ne rien renvoyer en données propres.",
      expect: "0 ligne — aucun double-crédit détecté (contrôle sain)." },
    "ra-amount-sanity": { title: "Cohérence des montants & valeurs aberrantes",
      note: "Les montants doivent rester dans une plage saine. Zéro/négatif ou très hors norme = erreur (fuite) ou fraude.",
      expect: "Aucun zéro/négatif ; une valeur unique de 10 000 DJF ressort (100× le plancher de 100 DJF)." },
    // ---- Fraud ----
    "fr-velocity": { title: "Vélocité de recharge (même MSISDN, fenêtre courte)",
      note: "Un numéro recevant de nombreuses recharges dans une fenêtre serrée peut signaler un abus de voucher/revendeur ou un compte compromis. Le jeu couvre ~80 min, donc 2+ recharges = activité répétée.",
      expect: "28 MSISDN avec 2+ recharges ; le plus actif en a 4." },
    "fr-top-spenders": { title: "Valeur par MSISDN (classement)",
      note: "Classer les abonnés par valeur totale de recharge. Les gros montants sont des VIP légitimes ou des mules déplaçant de la valeur — à examiner.",
      expect: "En tête, la recharge unique de 10 000 DJF ; quelques-uns dépassent 4 000 DJF." },
    "fr-highvalue": { title: "Recharges à valeur aberrante élevée",
      note: "Les grosses recharges uniques sont rares et à fort impact — chacune mérite un examen manuel. Notez le canal qui les a portées.",
      expect: "5 recharges ≥ 3 000 DJF, en tête une de 10 000 DJF sur le canal CAC." },
    "fr-structuring": { title: "Structuration (nombreuses petites recharges)",
      note: "Fractionner la valeur en plusieurs petites recharges peut viser à rester sous un seuil de contrôle. Signalez les numéros à recharges répétées < 500 DJF.",
      expect: "2 MSISDN avec plusieurs recharges < 500 DJF (ajustez le seuil pour explorer)." },
    "fr-offhours": { title: "Concentration hors-heures",
      note: "Quand l'activité a-t-elle lieu ? Un pic aux petites heures peut indiquer un abus automatisé plutôt que de vrais clients.",
      expect: "100 % des recharges tombent entre 23h00–01h59 — l'heure 00 seule fait 791 recharges / ~500 300 DJF." },
    "fr-rare-channel": { title: "Anomalie de canal rare",
      note: "Les canaux qui n'apparaissent presque jamais méritent un examen — un canal mal configuré ou pirate peut faire fuir ou blanchir de la valeur.",
      expect: "Des canaux à faible volume comme Fleex (1) et SabaAB (2) ressortent." },
    "fr-currency": { title: "Anomalie de devise (contrôle)",
      note: "Opération mono-devise (DJF), donc toute autre devise serait une anomalie. Ne renvoie rien ici — un contrôle qui prouve que la règle est bien branchée.",
      expect: "0 ligne — toutes les recharges sont en DJF (contrôle sain)." },
    // ---- Lab ----
    "lab-1": { title: "1 · Votre première requête",
      note: "Renvoyer les 20 premières recharges. Cliquez une table dans la barre latérale pour voir ses colonnes.",
      expect: "20 lignes sur les colonnes de air_a6." },
    "lab-2": { title: "2 · Filtrer & trier",
      note: "Afficher les recharges ≥ 2 000 DJF, les plus récentes d'abord.",
      expect: "Les recharges de valeur élevée, triées par temps." },
    "lab-3": { title: "3 · Agréger",
      note: "Valeur totale de recharge par canal. Ajoutez round(...) pour arrondir la colonne monétaire.",
      expect: "Une ligne par canal avec comptes et totaux." },
    "lab-4": { title: "4 · HAVING (trouver les répétitions)",
      note: "Ne garder que les numéros rechargés plus d'une fois — votre premier signal de fraude.",
      expect: "Les MSISDN avec 2+ recharges." },
    "lab-5": { title: "5 · Fonctions de temps",
      note: "Utilisez hour(timeStamp) pour voir où l'activité se concentre.",
      expect: "Recharges regroupées par heure de la journée." },
    "lab-6": { title: "6 · Fonctions fenêtre",
      note: "Classer les plus grosses recharges de chaque canal avec row_number(). Un avant-goût du SQL analytique.",
      expect: "Les 3 plus grosses recharges par canal." },
  };
  const Q = g.CDR_QUERIES;
  if (!Q) return;
  [].concat(Q.ra || [], Q.fraud || [], Q.lab || []).forEach(o => {
    const f = FR[o.id];
    if (f) { o.title_fr = f.title; o.note_fr = f.note; o.expect_fr = f.expect; }
  });
})(window);
