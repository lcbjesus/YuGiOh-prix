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
ENTETE_LATEST = ["card_id", "name"] + SOURCES


def telecharger():
    """Télécharge toutes les cartes (un seul appel, comme le demande l'API)."""
    requete = urllib.request.Request(
        API_URL, headers={"User-Agent": "yugioh-price-collector (projet perso)"}
    )
    with urllib.request.urlopen(requete, timeout=120) as reponse:
        return json.load(reponse)


def extraire_prix(donnees):
    """Transforme la réponse de l'API en {card_id: {name, prix...}}."""
    cartes = {}
    for carte in donnees.get("data", []):
        prix_liste = carte.get("card_prices") or [{}]
        prix = prix_liste[0]
        cartes[str(carte["id"])] = {
            "name": carte.get("name", ""),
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
            ecrivain.writerow([card_id, carte["name"]] + [carte[s] for s in SOURCES])

    print(f"{aujourdhui} : {len(nouveaux)} cartes lues, {len(changements)} prix changés.")


if __name__ == "__main__":
    main()
