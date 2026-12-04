from datetime import date as D

from ontara.recupera.festivos import festivos, pascua, sumar_dias_habiles


def test_festivos_2026():
    esperados = [D(2026, 1, 1), D(2026, 1, 12), D(2026, 3, 23), D(2026, 4, 2), D(2026, 4, 3), D(2026, 5, 1),
                 D(2026, 5, 18), D(2026, 6, 8), D(2026, 6, 15), D(2026, 6, 29), D(2026, 7, 20), D(2026, 8, 7),
                 D(2026, 8, 17), D(2026, 10, 12), D(2026, 11, 2), D(2026, 11, 16), D(2026, 12, 8), D(2026, 12, 25)]
    assert list(festivos(2026)) == esperados


def test_pascua():
    assert [pascua(a) for a in (2024, 2025, 2026, 2027)] == [D(2024, 3, 31), D(2025, 4, 20), D(2026, 4, 5),
                                                             D(2027, 3, 28)]


def test_dias_habiles_saltan_festivos():
    # Remisión del martes 31 de marzo de 2026: jueves y viernes santos no cuentan.
    assert sumar_dias_habiles(D(2026, 3, 31), 5) == D(2026, 4, 9)
    # Sin festivos en medio: lunes 2 de febrero + 5 hábiles = lunes 9.
    assert sumar_dias_habiles(D(2026, 2, 2), 5) == D(2026, 2, 9)
    # Cruza fin de año: 24 dic + 5 hábiles, sin 25 dic ni 1 ene (Reyes 2027 se pasa al lunes 11).
    assert sumar_dias_habiles(D(2026, 12, 24), 5) == D(2027, 1, 4)
