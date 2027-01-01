# RIKA Regulator

🇬🇧 [English version](README.md) · 🇩🇪 [Deutsche Version](README.de.md)

Régulation intelligente d'un **poêle à granulés RIKA** dans Home Assistant, au-dessus
de l'intégration [Rika Firenet](https://github.com/antibill51/rika-firenet-custom-component).

En mode Confort, un poêle RIKA fonctionne en tout-ou-rien : il démarre à
`consigne − hystérésis`, chauffe jusqu'à `consigne + hystérésis` et dépasse.
RIKA Regulator fait de Home Assistant le thermostat et **module la puissance** pour
atteindre la consigne en douceur et la tenir, avec moins de cycles marche/arrêt et
moins de granulés.

<p align="center">
  <img src="https://raw.githubusercontent.com/leregis35/rika-regulator/main/docs/screenshots/main.png" width="260" alt="Vue principale">
  <img src="https://raw.githubusercontent.com/leregis35/rika-regulator/main/docs/screenshots/curves.png" width="260" alt="Courbes de température et de puissance">
  <img src="https://raw.githubusercontent.com/leregis35/rika-regulator/main/docs/screenshots/regulation.png" width="260" alt="Régulation">
</p>
<p align="center">
  <img src="https://raw.githubusercontent.com/leregis35/rika-regulator/main/docs/screenshots/pellets.png" width="260" alt="Granulés et température extérieure">
  <img src="https://raw.githubusercontent.com/leregis35/rika-regulator/main/docs/screenshots/settings.png" width="260" alt="Réglages">
</p>
<p align="center"><sub>Le tableau de bord complet du dossier examples (aussi en anglais et en allemand).</sub></p>

## Fonctions

- **Mode manuel piloté par HA** : la puissance envoyée est réellement appliquée.
- **Démarrage / arrêt avec hystérésis**, durées minimales de chauffe et d'arrêt.
- **100 % pendant 5 minutes après chaque démarrage** (décrassage), puis modulation.
- **Modulation anticipée** sur la température *prévue*, avec une bande centrée sur la
  consigne : le poêle ralentit *avant* d'atteindre la consigne.
- **Relance** à 100 % quand on est loin de la consigne (le matin), avec une rampe.
- **Priorité FireNet** : toute modification faite dans l'application FireNet ou sur le
  poêle est détectée, et la régulation se met en retrait. HA reprend la main au
  prochain changement de plage, après une durée maximale, ou dès que vous agissez dans HA.
- **Modes** : Auto (planning), Confort, Éco, Télétravail (arrêt automatique à l'heure
  choisie, 17 h 30 par défaut), Vacances. Bouton **Boost**.
- **Retour de vacances** : réglez la date et l'heure de retour avant de partir ; le mode
  Vacances se termine seul (retour en Auto) et, avec le démarrage anticipé, la maison est à
  la consigne Confort à votre arrivée. En Vacances, une prise de main depuis FireNet (pour
  rentrer plus tôt, par exemple) dure **24 h** au lieu de 3 h et ne s'arrête pas aux
  changements de plage ; ensuite Home Assistant reprend seul.
- **Remise en main sûre** : couper la régulation rend le poêle à son thermostat
  Confort (en manuel, un RIKA ne s'arrête jamais tout seul).
- Configuration dans l'interface, en français, en anglais et en allemand, diagnostics téléchargeables.

## Prérequis

- Home Assistant 2024.11 ou plus récent.
- L'intégration [Rika Firenet](https://github.com/antibill51/rika-firenet-custom-component).

## Installation

1. **Home Assistant 2026.11 et plus récent :** **Paramètres → Marketplace → Ajouter depuis un lien**
   → `https://github.com/leregis35/rika-regulator` (catégorie **Intégration**), puis installez.
   **Versions antérieures :** HACS → ⋮ → **Dépôts personnalisés** → même adresse, catégorie
   **Intégration**, installez puis redémarrez Home Assistant.
2. **Paramètres → Appareils et services → Ajouter une intégration → RIKA Regulator** :
   choisissez le poêle, vérifiez les entités pré-remplies, puis activez l'interrupteur
   **Régulation**.

L'interrupteur **Marche** est l'arrêt général : coupé, le poêle est éteint et plus rien ne
le rallume (planning, démarrage anticipé, boost) jusqu'à ce qu'on le remette sur Marche.
Un allumage depuis l'application FireNet reste possible. À ne pas confondre avec
**Régulation** coupée, qui rend la main au thermostat Confort du poêle.

## Planning Confort

L'intégration a un **planning hebdomadaire intégré** : une ligne par jour avec les plages
Confort, par exemple `06:00-08:30, 17:30-22:30` (**Configurer**, 2e étape). En mode **Auto**,
la consigne Confort s'applique pendant ces plages et la consigne Éco en dehors ; un jour vide
= Éco toute la journée. Par défaut : semaine `06:00-08:30, 17:30-22:30`, week-end
`07:30-23:00`. Le capteur **Plage Confort** indique la plage en cours et la prochaine bascule.

Vous préférez l'éditeur graphique de l'entrée *Planning* de Home Assistant ? Choisissez-la
comme **Planning externe** dans les options : elle remplace alors le planning intégré.
Chaque bloc peut porter une donnée `mode` (« Plus d'options » → Données supplémentaires) :
un bloc sans `mode` ou avec `mode: confort` (ou `comfort`) est une plage Confort, tout
autre valeur (`nuit_absence`, `eco`…) compte comme Éco. Un planning actif 24 h/24 avec des
blocs `confort` et `nuit_absence` fonctionne donc, démarrage anticipé compris.

## Démarrage anticipé (apprentissage)

RIKA Regulator **apprend la vitesse de montée en température de votre pièce** : à chaque
démarrage du poêle (par l'intégration, un package YAML ou FireNet en manuel), il mesure le
délai d'allumage (jusqu'au premier +0,2 °C) et la vitesse moyenne jusqu'à la consigne − 0,2 °C,
avec la température extérieure. Les montées de moins de 0,8 °C et celles faites dans le mode
Confort du poêle sont ignorées. **L'apprentissage fonctionne même
interrupteur Régulation coupé.**

Avec l'interrupteur **Démarrage anticipé** (coupé par défaut), en mode Auto, le poêle démarre
*avant* la plage Confort pour que la pièce soit à la consigne (− 0,2 °C) à l'heure prévue :
`démarrage = début de plage − (délai d'allumage + écart ÷ vitesse apprise)`, dans la limite de
l'**avance max.** (3 h par défaut). L'objectif est le début de la prochaine plage Confort du
planning (intégré ou externe) : chaque jour suit son propre planning. Sans apprentissage :
1 °C/h et 30 min d'allumage ; à partir de 4 montées sur au moins 3 °C d'écart de température
extérieure, la vitesse suit la météo (seulement si elle est plus lente par temps froid).

## Arrêt anticipé appris

Après un arrêt, la chaleur accumulée dans le poêle continue de chauffer la pièce, surtout par
temps doux (mesuré : +0,0 °C par 2 °C dehors, jusqu'à +1,1 °C par 11 °C). RIKA Regulator apprend
cette hausse à chaque arrêt et, avec **Arrêt anticipé** (activé par défaut), arrête le poêle
plus tôt d'autant, en restant au moins 0,1 °C au-dessus de la consigne. Le capteur **Hausse après
arrêt apprise** indique la valeur et le décalage appliqué.

Les capteurs **Vitesse de montée apprise** et **Heure de démarrage anticipé** montrent ce que
ferait l'intégration, même avant d'activer la fonction.

## Réglages de la courbe

Toute la courbe de puissance se règle depuis la page de l'appareil, partie Configuration :

| Réglage | Défaut |
|---|---|
| Puissance maximale / minimale | 80 % / 50 % |
| Anticipation de l'inertie | 30 min |
| Bande de modulation | 1,0 °C (avec l'arrêt anticipé appris, la puissance mini est atteinte 0,1 °C avant le point d'arrêt) |
| Hystérésis | 0,5 °C |
| Durée minimale de chauffe / d'arrêt | 30 min / 15 min |
| Puissance au démarrage / durée | 100 % / 5 min |
| Écart de relance / puissance de relance | 1,5 °C / 100 % (relance désactivée si puissance de relance = puissance maximale) |
| Durée max. priorité FireNet | 3 h |

- Dépassement après la montée → augmentez l'anticipation ou baissez la puissance maximale.
- La pièce se stabilise sous la consigne → montez un peu la puissance minimale.
- Évitez une puissance minimale sous 45-50 % : de longues heures à très faible
  puissance encrassent le foyer.

## Tableau de bord

[`examples/dashboard-rika-fr.yaml`](examples/dashboard-rika-fr.yaml) : le tableau de bord
(aussi en [anglais](examples/dashboard-rika-en.yaml) et en
[allemand](examples/dashboard-rika-de.yaml)) complet, noir aux flammes orange (bouton Marche / arrêt général, carte thermostat, boutons de mode, consignes avec +/−,
planning, graphiques granulés et températures, courbes de puissance, état technique,
réglages). Cartes HACS nécessaires : `button-card`, `card-mod`, `layout-card`,
`apexcharts-card` et `browser_mod`. Remplacez `my_stove` par le nom de votre poêle et
`sensor.outdoor_temperature` par votre sonde extérieure. Pour le fond aux flammes, copiez
[`examples/rika_background.png`](examples/rika_background.png) dans
`/config/www/rika_background.png` (facultatif : sans image, un fond noir aux lueurs orange
en CSS s'affiche ; vous pouvez aussi mettre votre propre image).

## Stock de granulés (trémie 3D)

<p align="center">
  <img src="https://raw.githubusercontent.com/leregis35/rika-regulator/main/docs/screenshots/hopper.png" width="520" alt="Trémie à granulés en 3D">
</p>

Un package Home Assistant facultatif estime les granulés restants, affichés par une trémie
en 3D dans le tableau de bord complet. Aucun capteur n'est nécessaire dans la trémie : le
stock est calculé à partir du compteur de consommation FireNet, corrigé par un coefficient
appris au fil de vos remplissages.

1. Copiez [`examples/pellet_stock/pellet_stock_fr.yaml`](examples/pellet_stock/pellet_stock_fr.yaml)
   dans `/config/packages/`, réglez le nom du poêle, la capacité de la trémie (40 kg par
   défaut), le poids d'un sac et le seuil d'alerte, puis redémarrez.
2. Remplissez la trémie à ras bord et appuyez sur **Plein fait**.
3. À chaque remplissage, appuyez sur **Sac versé** pour un sac entier, ou corrigez **Versé
   depuis le dernier plein**. Quand la trémie est à ras bord, appuyez sur **Plein fait**.

Le coefficient s'applique à partir de 60 kg comptés par FireNet entre deux pleins. Une alerte
est envoyée à 30 % (notification Home Assistant par défaut ; le fichier explique comment la
recevoir sur votre téléphone). Le niveau est une estimation et la forme de la trémie est
schématique.

## Migration depuis le package YAML

Installez l'intégration, recopiez vos consignes et réglages dans les nouvelles entités,
**puis supprimez le package YAML** (deux régulations ne doivent jamais tourner en même
temps) et redémarrez.

## Avertissement

Cette intégration envoie des commandes à un appareil de chauffage. Elle ne remplace pas
les sécurités du poêle. Utilisation à vos risques ; surveillez son comportement les
premiers jours.
