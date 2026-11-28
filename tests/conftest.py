import pytest

from supply_chain import config, etl, generate_data, pipeline, warehouse


@pytest.fixture(scope="session")
def built(tmp_path_factory):
    """Run the whole pipeline once into a temp directory."""
    tmp = tmp_path_factory.mktemp("sc")
    raw_dir = tmp / "raw"
    original = config.RAW_DIR
    config.RAW_DIR = raw_dir
    try:
        truth = generate_data.main()
    finally:
        config.RAW_DIR = original
    clean, log = etl.run(raw_dir)
    star = pipeline.build_star(clean)
    db = warehouse.load(star, tmp / "warehouse.db")
    return {"truth": truth, "clean": clean, "log": log, "star": star, "db": db}
