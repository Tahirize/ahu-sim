# Journal des versions

## 0.1.0 (29 novembre 2026)

Première version publique.

- CTA à débit constant et trois zones : mélange, batteries chaude et froide, ventilateur, régulation en cascade, économiseur, horaires.
- Serveurs BACnet/IP (sorties commandables, forçage par priorité) et Modbus TCP (flottants 32 bits, forçages en registres de maintien).
- Neuf défauts datés et paramétrables ; jeux de données CSV étiquetés, avec valeurs vraies en option.
- Liste des points en CSV et au format EDE, avec les classes Brick.
- Scénarios TOML ; image Docker ; tests de bout en bout des deux protocoles.
