# Remaining large regression suites

Non-TestCase method domains hold the sync, enforcement admission/dependency and
remedy regression bodies. Public test classes retain their names, base classes,
helpers, class fields and setup/teardown (including super calls). Other smaller
classes remain in their original files. Dependency references use each public
class's actual module namespace, preserving fixture monkeypatches.

The certificate covers all 116 original methods in the seven extracted classes,
including retained helpers. Original assertions are unchanged. Discovery stays
on the original public test IDs; these modules do not create duplicate suites.
