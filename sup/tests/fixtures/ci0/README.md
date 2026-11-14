G125 fixture: extracted version, one unchanged entry from each of the eight schema-checked execution_policy objects, authority.status and the first slice identity/order/kind from master-plan.json. Remaining operator tasks, decisions and source pointers are unnecessary for load_plan shape validation.

Source SHA-256: 973df172a1b1af02967770aa996ea1fb47c73a23dd3ca1cbcf79501371e31c46

Review scope: this fixture exercises approved-v53 shape validation, including all eight execution_policy objects. It deliberately does not exercise the full operator plan or its task contents. The G125 version and execution_policy assertions remain unchanged; full-plan integration coverage belongs to a separately provisioned plan test.
