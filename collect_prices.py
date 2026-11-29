#!/usr/bin/env python3
"""
Collecteur quotidien de prix Yu-Gi-Oh!

Chaque jour, ce script :
  1. télécharge la liste de toutes les cartes depuis l'API YGOPRODeck,
  2. compare les prix avec ceux de la veille (fichier latest.csv),
  3. ajoute dans history.csv UNIQUEMENT les cartes dont le prix a changé.

Pourquoi seulement les changements ? Pour que le fichier reste petit
(il y a environ 13 000 cartes, la plupart ne changent pas de prix chaque jour).
La courbe d'une carte se reconstruit en gardant le dernier prix connu
jusqu'au prochain changement.

Utilisation :
    python collect_prices.py                 # télécharge depuis l'API
    python collect_prices.py --input x.json  # test avec un fichier local
"""

import argparse
import csv
import json
import re
import sys
import urllib.request
from datetime import date
from pathlib import Path

API_URL = "https://db.ygoprodeck.com/api/v7/cardinfo.php"
DOSSIER = Path(__file__).parent
HISTORY = DOSSIER / "history.csv"
LATEST = DOSSIER / "latest.csv"

# Les prix suivis (noms utilisés par l'API)
SOURCES = ["cardmarket_price", "tcgplayer_price", "ebay_price"]
ENTETE_HISTORY = ["date", "card_id", "name"] + SOURCES
# name_fr, codes puis versions sont en DERNIÈRES colonnes pour ne pas décaler les autres
ENTETE_LATEST = ["card_id", "name"] + SOURCES + ["name_fr", "codes", "versions"]


def telecharger(langue=None):
    """Télécharge toutes les cartes (un seul appel par langue, comme le demande l'API)."""
    url = API_URL + (f"?language={langue}" if langue else "")
    requete = urllib.request.Request(
        url, headers={"User-Agent": "yugioh-price-collector (projet perso)"}
    )
    with urllib.request.urlopen(requete, timeout=120) as reponse:
        return json.load(reponse)


def cle_set(code):
    """'LOB-EN005' et 'LOB-FR005' deviennent tous les deux 'LOB-5' (sans la langue)."""
    m = re.match(r"^([A-Za-z0-9]{2,6})-([A-Za-z]{0,3})(\d{1,4})$", (code or "").strip())
    return f"{m.group(1).upper()}-{int(m.group(3))}" if m else None


def versions_de(carte):
    """Liste compacte des versions d'une carte : 'LOB-EN005~UR~12.50 SDY-006~C~0.30'.
    Chaque version = code de set ~ rareté (abréviation) ~ prix en dollars (champ set_price de l'API)."""
    vues, sorties = set(), []
    for e in carte.get("card_sets") or []:
        code = (e.get("set_code") or "").strip().replace(" ", "")
        rarete = (e.get("set_rarity_code") or "").strip().strip("()") or \
                 (e.get("set_rarity") or "").strip().replace(" ", "_")
        if not code or (code, rarete) in vues:
            continue
        vues.add((code, rarete))
        prix = str(e.get("set_price") or "").strip()
        sorties.append(f"{code}~{rarete.replace('~', '')}~{prix}")
    return " ".join(sorties)


def extraire_prix(donnees):
    """Transforme la réponse de l'API en {card_id: {name, prix...}}."""
    cartes = {}
    for carte in donnees.get("data", []):
        prix_liste = carte.get("card_prices") or [{}]
        prix = prix_liste[0]
        codes = {cle_set(e.get("set_code")) for e in carte.get("card_sets") or []}
        cartes[str(carte["id"])] = {
            "name": carte.get("name", ""),
            "codes": " ".join(sorted(c for c in codes if c)),
            "versions": versions_de(carte),
            **{source: prix.get(source, "") for source in SOURCES},
        }
    return cartes


def lire_latest():
    """Lit les prix de la veille (vide au tout premier lancement)."""
    if not LATEST.exists():
        return {}
    with LATEST.open(newline="", encoding="utf-8") as f:
        return {ligne["card_id"]: ligne for ligne in csv.DictReader(f)}


def main():
    parseur = argparse.ArgumentParser()
    parseur.add_argument("--input", help="fichier JSON local (pour tester)")
    parseur.add_argument("--input-fr", help="fichier JSON français local (pour tester)")
    args = parseur.parse_args()

    if args.input:
        with open(args.input, encoding="utf-8") as f:
            donnees = json.load(f)
    else:
        donnees = telecharger()

    nouveaux = extraire_prix(donnees)
    if len(nouveaux) < 1000 and not args.input:
        # Garde-fou : si l'API renvoie presque rien, on n'écrase rien.
        sys.exit(f"Réponse suspecte ({len(nouveaux)} cartes), abandon.")

    anciens = lire_latest()
    aujourdhui = date.today().isoformat()
    changements = []

    # Noms français : un second appel. Si ça échoue, ce n'est pas grave :
    # les prix sont relevés quand même et on garde les noms français de la veille.
    noms_fr = {}
    try:
        if args.input:
            if args.input_fr:
                with open(args.input_fr, encoding="utf-8") as f:
                    donnees_fr = json.load(f)
            else:
                donnees_fr = {"data": []}
        else:
            donnees_fr = telecharger("fr")
        noms_fr = {str(c["id"]): c.get("name", "") for c in donnees_fr.get("data", [])}
    except Exception as erreur:  # noqa: BLE001
        print(f"Noms français indisponibles aujourd'hui ({erreur}), on continue sans.")

    def nom_fr(card_id, nom_en):
        """Nom français si différent de l'anglais, sinon celui d'hier, sinon vide."""
        fr = noms_fr.get(card_id, "")
        if fr and fr != nom_en:
            return fr
        if not noms_fr:  # téléchargement raté : on garde l'ancien
            return (anciens.get(card_id) or {}).get("name_fr", "")
        return ""

    for card_id, carte in nouveaux.items():
        ancien = anciens.get(card_id)
        if ancien is None or any(
            str(ancien.get(s, "")) != str(carte[s]) for s in SOURCES
        ):
            changements.append(
                [aujourdhui, card_id, carte["name"]] + [carte[s] for s in SOURCES]
            )

    # 1) on ajoute les changements à l'historique
    nouveau_fichier = not HISTORY.exists()
    with HISTORY.open("a", newline="", encoding="utf-8") as f:
        ecrivain = csv.writer(f)
        if nouveau_fichier:
            ecrivain.writerow(ENTETE_HISTORY)
        ecrivain.writerows(changements)

    # 2) on remplace latest.csv par l'état du jour
    with LATEST.open("w", newline="", encoding="utf-8") as f:
        ecrivain = csv.writer(f)
        ecrivain.writerow(ENTETE_LATEST)
        for card_id, carte in nouveaux.items():
            ecrivain.writerow(
                [card_id, carte["name"]]
                + [carte[s] for s in SOURCES]
                + [nom_fr(card_id, carte["name"]), carte["codes"], carte["versions"]]
            )

    print(f"{aujourdhui} : {len(nouveaux)} cartes lues, {len(changements)} prix changés.")


if __name__ == "__main__":
    main()
