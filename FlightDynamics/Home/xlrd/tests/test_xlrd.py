"""Python 3 import smoke tests for the bundled legacy xlrd reader."""

from Home import xlrd
from Home.xlrd import biffh, formatting, formula


def test_bundled_xlrd_imports_on_supported_python():
    assert xlrd.__VERSION__ == "0.6.1"
    assert biffh.is_cell_opcode(biffh.XL_NUMBER)
    assert formatting.is_date_format_string(None, "yyyy-mm-dd")
    assert formula.is_error_opcode(0x07)
