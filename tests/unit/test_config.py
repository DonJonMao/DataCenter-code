from datacenter_rag.config import load_settings


def test_load_settings(config_path):
    settings = load_settings(config_path)
    assert settings.app.env == "development"
    assert settings.paths.knowledge_base_dir.exists()
    assert settings.paths.slot_seed_path.exists()
