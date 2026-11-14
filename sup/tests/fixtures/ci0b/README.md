Review fixture for PlanCaseInventory: all 23 unchanged acceptance objects whose
part is PILOT-ENFORCE-0B/0C/0D/0E, extracted independently from master-plan-v53.json.
No acceptance object in those four parts was dropped or synthesized from the
implementation's enforce-case-map.json. Keys, descriptions, part attribution and
version are unchanged. Other plan content is outside this assertion's scope.

Verified source SHA-256:
973df172a1b1af02967770aa996ea1fb47c73a23dd3ca1cbcf79501371e31c46

Fixture SHA-256:
b76c8111d0b2fd9fe37052f6e04e1731f8a4da4f27918471ffe1bb11faac40c4

The test still compares the complete selected case-to-part map for equality,
requires nonempty positive/negative regression lists, and resolves every named
test to a callable. The fixture digest pins the reviewed source projection.
