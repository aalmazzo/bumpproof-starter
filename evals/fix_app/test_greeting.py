from greeting import greet


def test_greet_names_the_user() -> None:
    assert greet("Ada") == "Hello, Ada!"


def test_greet_keeps_other_names_apart() -> None:
    assert greet("Grace") == "Hello, Grace!"
