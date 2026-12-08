import importlib

DOMAIN_PACKAGES = (
    "auth",
    "courses",
    "documents",
    "ingestion",
    "indexing",
    "retrieval",
    "qa",
    "feedback",
    "audit",
    "evaluation",
)


def test_domain_packages_import_without_http_layer():
    for name in DOMAIN_PACKAGES:
        module = importlib.import_module(f"courseqa.domains.{name}")
        assert not any(
            imported.startswith("courseqa.api")
            for imported in vars(module).values()
            if isinstance(imported, str)
        )


def test_worker_entrypoint_exposes_main():
    worker = importlib.import_module("courseqa.worker.main")
    assert callable(worker.main)
