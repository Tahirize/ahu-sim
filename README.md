# ahu-sim

**Simulateur de centrale de traitement d'air (CTA) et de zones, en BACnet/IP et Modbus TCP, avec injection de défauts.**
AHU and zone simulator speaking BACnet/IP and Modbus TCP, with fault injection. [English below](#english).

[![tests](https://github.com/Tahirize/ahu-sim/actions/workflows/tests.yml/badge.svg)](https://github.com/Tahirize/ahu-sim/actions/workflows/tests.yml)
![licence](https://img.shields.io/badge/licence-Apache--2.0-blue)
![python](https://img.shields.io/badge/python-3.10%20%C3%A0%203.13-blue)

Tester une supervision, des alarmes, un tableau de bord ou un algorithme de détection de défauts demande un bâtiment qui
réagit. Sur site, les fenêtres d'essai sont courtes et l'on ne casse pas une vanne pour voir. Les simulateurs courants
exposent des registres qui ne réagissent à rien. `ahu-sim` simule une CTA à débit constant et trois zones qui se comportent
comme un vrai bâtiment, les expose en BACnet/IP et en Modbus TCP, et y injecte des défauts datés dont il garde la vérité.

## Ce que fait l'outil

- **Une CTA qui se comporte comme une CTA** : caisson de mélange, batterie chaude, batterie froide, ventilateur de soufflage,
  régulation en cascade (ambiance puis soufflage), séquence chaud, économiseur, froid, horaires d'occupation, relance du matin.
- **Trois zones** avec leur inertie, leurs apports internes et solaires, leurs déperditions.
- **BACnet/IP** (device 599) : entrées, sorties commandables, valeurs, états multiples. Un client peut forcer une sortie à une
  priorité de 1 à 15 et la relâcher en écrivant NULL, comme sur un automate réel.
- **Modbus TCP** (port 5020) : toutes les valeurs en registres d'entrée, consignes et forçages en registres de maintien.
- **Neuf défauts** datés et paramétrables : registre bloqué, vanne qui fuit ou bloquée, sonde décalée ou qui dérive,
  ventilateur arrêté malgré la commande, marche forcée oubliée.
- **Jeux de données étiquetés** en CSV : trois semaines simulées en quelques secondes, une colonne `fault` qui dit la vérité,
  et en option les valeurs vraies des capteurs faussés.
- **Liste des points** en CSV ou au format EDE (BACnet), avec la classe [Brick](https://brickschema.org) de chaque point.
  Elle se contrôle avec [bms-points](https://github.com/Tahirize/bms-points), du même auteur, qui la reconnaît à 100 %.

## Installation

```bash
pip install "ahu-sim[all] @ git+https://github.com/Tahirize/ahu-sim"
```

Python 3.10 à 3.13. Sans les extras, seuls le moteur, les jeux de données et les exports sont installés ;
`[modbus]` ajoute pymodbus, `[bacnet]` ajoute bacpypes3, `[all]` les deux.

Avec Docker :

```bash
docker build -t ahu-sim https://github.com/Tahirize/ahu-sim.git
docker run --rm --network host ahu-sim
```

## Démarrage rapide

```bash
# simulation en direct, une heure simulée par minute, BACnet sur l'interface par défaut, Modbus sur le port 5020
ahu-sim run --speed 60

# trois semaines de janvier avec six défauts, en CSV (6 049 lignes au pas de cinq minutes)
ahu-sim dataset --scenario scenarios/defauts-hiver.toml --truth --out defauts-hiver.csv

# liste des points au format EDE, à importer dans une supervision ou à contrôler
ahu-sim points --format ede > ahu-sim.ede.csv

# catalogue des défauts
ahu-sim faults
```

Adresse BACnet au format de bacpypes3 : `host` (interface par défaut), `192.168.1.20/24`, ou `127.0.0.1/8:47809` pour
plusieurs instances sur une même machine. `--modbus off` ou `--bacnet off` coupe un protocole.

## Points

| Point | Description | Unité | BACnet | Modbus IR | Modbus HR | Écriture | Classe Brick |
|---|---|---|---|---|---|---|---|
| `OAT` | Température extérieure | °C | analog-input 1 | 0 | - | non | `Outside_Air_Temperature_Sensor` |
| `RAT` | Température d'air repris | °C | analog-input 2 | 2 | - | non | `Return_Air_Temperature_Sensor` |
| `MAT` | Température d'air mélangé | °C | analog-input 3 | 4 | - | non | `Mixed_Air_Temperature_Sensor` |
| `SAT` | Température de soufflage | °C | analog-input 4 | 6 | - | non | `Supply_Air_Temperature_Sensor` |
| `SAT_SP` | Consigne de soufflage calculée | °C | analog-value 1 | 8 | - | non | `Supply_Air_Temperature_Setpoint` |
| `ZN1_T` | Température d'ambiance zone 1 | °C | analog-input 5 | 10 | - | non | `Zone_Air_Temperature_Sensor` |
| `ZN2_T` | Température d'ambiance zone 2 | °C | analog-input 6 | 12 | - | non | `Zone_Air_Temperature_Sensor` |
| `ZN3_T` | Température d'ambiance zone 3 | °C | analog-input 7 | 14 | - | non | `Zone_Air_Temperature_Sensor` |
| `OA_DMPR` | Commande du registre d'air neuf | % | analog-output 1 | 16 | 6 | forçage | `Damper_Position_Command` |
| `HC_VLV` | Commande de la vanne de batterie chaude | % | analog-output 2 | 18 | 8 | forçage | `Valve_Position_Command` |
| `CC_VLV` | Commande de la vanne de batterie froide | % | analog-output 3 | 20 | 10 | forçage | `Valve_Position_Command` |
| `SF_CMD` | Commande du ventilateur de soufflage | - | binary-output 1 | 22 | 12 | forçage | `Start_Stop_Command` |
| `SF_STS` | État du ventilateur de soufflage | - | binary-input 1 | 24 | - | non | `Fan_Status` |
| `SF_PWR` | Puissance électrique du ventilateur | kW | analog-input 8 | 26 | - | non | `Electric_Power_Sensor` |
| `HC_PWR` | Puissance thermique de la batterie chaude | kW | analog-input 9 | 28 | - | non | `Heating_Thermal_Power_Sensor` |
| `CC_PWR` | Puissance thermique de la batterie froide | kW | analog-input 10 | 30 | - | non | `Thermal_Power_Sensor` |
| `E_FAN` | Compteur d'énergie électrique de la ventilation | kWh | analog-input 11 | 32 | - | non | `Electric_Energy_Sensor` |
| `E_HEAT` | Compteur d'énergie thermique de chauffage | kWh | analog-input 12 | 34 | - | non | `Thermal_Energy_Usage_Sensor` |
| `E_COOL` | Compteur d'énergie thermique de refroidissement | kWh | analog-input 13 | 36 | - | non | `Thermal_Energy_Usage_Sensor` |
| `OCC` | Occupation selon l'horaire | - | binary-value 1 | 38 | - | non | `Occupancy_Status` |
| `ZN_SP` | Consigne d'ambiance | °C | analog-value 2 | 40 | 0 | oui | `Zone_Air_Temperature_Setpoint` |
| `MIN_OA` | Ouverture minimale d'air neuf | % | analog-value 3 | 42 | 2 | oui | `Min_Position_Setpoint_Limit` |
| `MODE` | Mode : 1 automatique, 2 marche forcée, 3 arrêt forcé | - | multi-state-value 1 | 44 | 4 | oui | `Mode_Command` |

**Modbus** : chaque valeur est un flottant IEEE 754 sur deux registres, mot de poids fort en premier. Registres d'entrée
(fonction 4) : tous les points. Registres de maintien (fonctions 3, 6, 16) : `ZN_SP` (0), `MIN_OA` (2), `MODE` (4), puis les
forçages `OA_DMPR_OVR` (6), `HC_VLV_OVR` (8), `CC_VLV_OVR` (10), `SF_CMD_OVR` (12). Un forçage reçoit un pourcentage
(ou 0 et 1 pour le ventilateur) ; une valeur négative le relâche ; à la lecture, -1 veut dire « pas de forçage ».
Tous les identifiants d'esclave reçoivent une réponse.

**BACnet** : la régulation écrit ses sorties à la priorité 16. Un client qui écrit à une priorité de 1 à 15 force la sortie ;
écrire NULL à la même priorité la relâche. Les consignes `ZN_SP` et `MIN_OA` sont des valeurs analogiques commandables,
`MODE` une valeur à états multiples (1 automatique, 2 marche forcée, 3 arrêt forcé). L'identifiant fabricant est 999, la valeur
de test de bacpypes3 : ce n'est pas un équipement certifié BTL.

## Défauts

| Défaut | Description | Paramètres (valeur par défaut) |
|---|---|---|
| `oa_damper_stuck` | Registre d'air neuf bloqué | `position` (1.0) |
| `heating_valve_leak` | Vanne de batterie chaude qui fuit | `leak` (0.25) |
| `heating_valve_stuck` | Vanne de batterie chaude bloquée | `position` (0.5) |
| `cooling_valve_stuck` | Vanne de batterie froide bloquée | `position` (0.5) |
| `sat_sensor_bias` | Sonde de soufflage décalée | `bias_k` (3.0) |
| `oat_sensor_bias` | Sonde extérieure décalée | `bias_k` (-4.0) |
| `zone_sensor_drift` | Sonde d'ambiance qui dérive | `zone` (1), `rate_k_per_day` (0.5) |
| `fan_failure` | Ventilateur arrêté malgré la commande | aucun |
| `schedule_override` | Marche forcée oubliée hors horaires | aucun |

Un défaut change la physique ou un capteur, jamais le nom d'un point : la supervision voit des symptômes, pas la cause.
La cause n'est écrite que dans la colonne `fault` des jeux de données (`none`, un identifiant, ou plusieurs joints par `+`).

## Scénarios

Un scénario est un fichier TOML : date de départ, durée, pas d'échantillonnage, graine, climat, horaires, consignes, zones,
défauts. Trois exemples dans [`scenarios/`](scenarios) : une semaine d'hiver sans défaut, trois semaines d'hiver avec six
défauts, une semaine d'été avec une vanne froide bloquée.

```toml
[simulation]
start = 2026-01-05T00:00:00
days = 14
step_s = 300
seed = 42

[schedule]
ahu_start = "06:30"
ahu_stop = "19:00"

[[fault]]
id = "oa_damper_stuck"
start = 2026-01-07T00:00:00
end = 2026-01-09T00:00:00
position = 1.0
```

## Le modèle

Toutes les équations sont dans [`src/ahu_sim/model.py`](src/ahu_sim/model.py), en unités SI.

- Mélange : `T_mel = f_an · T_ext + (1 − f_an) · T_rep`.
- Batteries : apport proportionnel à l'ouverture de vanne, borné par la température d'eau, avec un retard du premier ordre de 90 s.
- Ventilateur : puissance au cube de la vitesse, chaleur du moteur rendue à l'air.
- Zone : `C · dT/dt = UA · (T_ext − T) + apports internes + apports solaires + débit · cp · (T_souf − T)`.
- Climat synthétique tempéré (cosinus annuel et journalier, bruit lent) : ce ne sont pas des relevés météorologiques.
- Régulations PI avec anti-emballement ; capteurs bruités (écart type 0,05 K) ; tirages reproductibles par graine.

## Limites

Version 0.1. Débit d'air constant (pas de VAV), pas d'humidité ni de pression, vannes et registres linéaires, une seule CTA.
Les valeurs sont simulées : l'outil sert à tester et à former, pas à dimensionner une installation ni à prédire la
consommation d'un bâtiment réel. Les retours et les contributions sont bienvenus : [issues](https://github.com/Tahirize/ahu-sim/issues).

## Auteur et licence

Développé par Tahirize Mohammed ALI, fondateur de [LTS · Lavoisier Tech Solutions](https://lavoisier.tech).
Licence [Apache 2.0](LICENSE).

---

## English

**ahu-sim** simulates a constant air volume air handling unit and three thermal zones that behave like a real building, and
exposes them over BACnet/IP (device 599) and Modbus TCP (port 5020), with dated fault injection and labelled datasets.

- Mixing box, heating and cooling coils, supply fan, cascaded PI control, heating, economiser and cooling sequence, schedule.
- BACnet/IP: inputs, commandable outputs and values, multi-state mode. Clients can override an output at priority 1 to 15
  and release it by writing NULL; the controller writes at priority 16.
- Modbus TCP: every value as float32 (most significant word first) in input registers; setpoints and overrides in holding
  registers (`ZN_SP` 0, `MIN_OA` 2, `MODE` 4, `OA_DMPR_OVR` 6, `HC_VLV_OVR` 8, `CC_VLV_OVR` 10, `SF_CMD_OVR` 12; a negative
  value releases an override).
- Nine faults: stuck damper, leaking or stuck valves, sensor bias and drift, fan failure, schedule override.
- Labelled CSV datasets (`fault` column, optional ground truth of the faulted sensors) and point lists in CSV or BACnet EDE,
  with the [Brick](https://brickschema.org) class of each point.

```bash
pip install "ahu-sim[all] @ git+https://github.com/Tahirize/ahu-sim"
ahu-sim run --speed 60 --lang en
ahu-sim dataset --scenario scenarios/defauts-hiver.toml --truth --out winter-faults.csv
ahu-sim points --format ede --lang en
```

Version 0.1: constant air volume only, no humidity or pressure, linear valves and dampers, synthetic climate. Simulated values,
for testing and training, not for sizing or predicting a real building. Developed by Tahirize Mohammed ALI, founder of
[LTS · Lavoisier Tech Solutions](https://lavoisier.tech). Apache 2.0 licence.
