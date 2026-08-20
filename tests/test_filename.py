from fba_label_tool.filename import sanitize_filename


def test_filename_preserves_expected_characters() -> None:
    value = "TO-BK DOD_Dkt + (M)[1]"
    assert sanitize_filename(value) == value


def test_filename_replaces_only_invalid_windows_characters() -> None:
    assert sanitize_filename('A<B>:C"D/E\\F|G?H*') == "A_B__C_D_E_F_G_H_"

