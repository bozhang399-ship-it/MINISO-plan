def test_package_exposes_version() -> None:
    import productpilot

    assert productpilot.__version__ == "0.1.0"
