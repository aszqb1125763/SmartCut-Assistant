# Tests

Regression tests live here so the repository root stays focused on application entry points and runtime modules. The suite uses the Python standard-library unittest runner; shared test fixtures are imported from the tests package.

From the repository root, run the full suite with python -m unittest discover -q. Run a focused module with python -m unittest -q tests.test_product_release.
