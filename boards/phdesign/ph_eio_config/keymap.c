/*
 * Layout derived from PH60-SC_V2_EVO in ph_lite-zmk-config.
 * Copyright (c) 2025 Team PHDesign
 * SPDX-License-Identifier: MIT
 */

#include <zephyr/devicetree.h>
#include <zephyr/sys/util.h>
#include <zephyr/usb/class/hid.h>

#include "keyboard/keyboard.h"

#define MATRIX_ROWS 5U
#define MATRIX_COLUMNS 14U

BUILD_ASSERT(MATRIX_ROWS == DT_PROP_LEN(DT_NODELABEL(elide_matrix), row_gpios));
BUILD_ASSERT(MATRIX_COLUMNS == DT_PROP_LEN(DT_NODELABEL(elide_matrix), col_gpios));
BUILD_ASSERT(MATRIX_ROWS <= ELIDE_KEYBOARD_MAX_ROWS && MATRIX_COLUMNS <= ELIDE_KEYBOARD_MAX_COLUMNS);

/* Each entry specifies Base, Fn, then Arrows, with zero inheriting the next layer. */
static const struct elide_key_binding bindings[MATRIX_ROWS * MATRIX_COLUMNS] = {
    [0 * MATRIX_COLUMNS +  0] = {HID_KEY_ESC, HID_KEY_GRAVE},
    [0 * MATRIX_COLUMNS +  1] = {HID_KEY_1, HID_KEY_F1},
    [0 * MATRIX_COLUMNS +  2] = {HID_KEY_2, HID_KEY_F2},
    [0 * MATRIX_COLUMNS +  3] = {HID_KEY_3, HID_KEY_F3},
    [0 * MATRIX_COLUMNS +  4] = {HID_KEY_4, HID_KEY_F4},
    [0 * MATRIX_COLUMNS +  5] = {HID_KEY_5, HID_KEY_F5},
    [0 * MATRIX_COLUMNS +  6] = {HID_KEY_6, HID_KEY_F6},
    [0 * MATRIX_COLUMNS +  7] = {HID_KEY_7, HID_KEY_F7},
    [0 * MATRIX_COLUMNS +  8] = {HID_KEY_8, HID_KEY_F8},
    [0 * MATRIX_COLUMNS +  9] = {HID_KEY_9, HID_KEY_F9},
    [0 * MATRIX_COLUMNS + 10] = {HID_KEY_0, HID_KEY_F10},
    [0 * MATRIX_COLUMNS + 11] = {HID_KEY_MINUS, HID_KEY_F11},
    [0 * MATRIX_COLUMNS + 12] = {HID_KEY_EQUAL, HID_KEY_F12},
    [0 * MATRIX_COLUMNS + 13] = {HID_KEY_BACKSPACE, HID_KEY_DELETE},

    [1 * MATRIX_COLUMNS +  0] = {HID_KEY_TAB},
    [1 * MATRIX_COLUMNS +  1] = {HID_KEY_Q},
    [1 * MATRIX_COLUMNS +  2] = {HID_KEY_W, HID_KEY_UP},
    [1 * MATRIX_COLUMNS +  3] = {HID_KEY_E},
    [1 * MATRIX_COLUMNS +  4] = {HID_KEY_R, ELIDE_KEY_BLOCKED},
    [1 * MATRIX_COLUMNS +  5] = {HID_KEY_T},
    [1 * MATRIX_COLUMNS +  6] = {HID_KEY_Y},
    [1 * MATRIX_COLUMNS +  7] = {HID_KEY_U},
    [1 * MATRIX_COLUMNS +  8] = {HID_KEY_I},
    [1 * MATRIX_COLUMNS +  9] = {HID_KEY_O},
    [1 * MATRIX_COLUMNS + 10] = {HID_KEY_P, HID_KEY_SYSRQ},
    [1 * MATRIX_COLUMNS + 11] = {HID_KEY_LEFTBRACE, HID_KEY_HOME},
    [1 * MATRIX_COLUMNS + 12] = {HID_KEY_RIGHTBRACE, HID_KEY_END},
    [1 * MATRIX_COLUMNS + 13] = {HID_KEY_BACKSLASH, ELIDE_KEY_BLOCKED},

    [2 * MATRIX_COLUMNS +  0] = {HID_KEY_CAPSLOCK},
    [2 * MATRIX_COLUMNS +  1] = {HID_KEY_A, HID_KEY_LEFT},
    [2 * MATRIX_COLUMNS +  2] = {HID_KEY_S, HID_KEY_DOWN},
    [2 * MATRIX_COLUMNS +  3] = {HID_KEY_D, HID_KEY_RIGHT},
    [2 * MATRIX_COLUMNS +  4] = {HID_KEY_F},
    [2 * MATRIX_COLUMNS +  5] = {HID_KEY_G},
    [2 * MATRIX_COLUMNS +  6] = {HID_KEY_H},
    [2 * MATRIX_COLUMNS +  7] = {HID_KEY_J},
    [2 * MATRIX_COLUMNS +  8] = {HID_KEY_K},
    [2 * MATRIX_COLUMNS +  9] = {HID_KEY_L},
    [2 * MATRIX_COLUMNS + 10] = {HID_KEY_SEMICOLON, HID_KEY_PAGEUP},
    [2 * MATRIX_COLUMNS + 11] = {HID_KEY_APOSTROPHE, HID_KEY_PAGEDOWN},
    [2 * MATRIX_COLUMNS + 12] = {HID_KEY_ENTER},

    [3 * MATRIX_COLUMNS +  0] = {0xe1},
    [3 * MATRIX_COLUMNS +  2] = {HID_KEY_Z, ELIDE_KEY_BLOCKED},
    [3 * MATRIX_COLUMNS +  3] = {HID_KEY_X, ELIDE_KEY_BLOCKED},
    [3 * MATRIX_COLUMNS +  4] = {HID_KEY_C},
    [3 * MATRIX_COLUMNS +  5] = {HID_KEY_V},
    [3 * MATRIX_COLUMNS +  6] = {HID_KEY_B, ELIDE_KEY_BLOCKED},
    [3 * MATRIX_COLUMNS +  7] = {HID_KEY_N},
    [3 * MATRIX_COLUMNS +  8] = {HID_KEY_M},
    [3 * MATRIX_COLUMNS +  9] = {HID_KEY_COMMA},
    [3 * MATRIX_COLUMNS + 10] = {HID_KEY_DOT},
    [3 * MATRIX_COLUMNS + 11] = {HID_KEY_SLASH},
    [3 * MATRIX_COLUMNS + 12] = {0xe5, 0, HID_KEY_UP},
    [3 * MATRIX_COLUMNS + 13] = {ELIDE_KEY_TOGGLE_ARROWS, 0, ELIDE_KEY_TOGGLE_ARROWS},

    [4 * MATRIX_COLUMNS +  0] = {0xe0},
    [4 * MATRIX_COLUMNS +  1] = {0xe3},
    [4 * MATRIX_COLUMNS +  2] = {0xe2},
    [4 * MATRIX_COLUMNS +  6] = {HID_KEY_SPACE},
    [4 * MATRIX_COLUMNS + 10] = {0xe6},
    [4 * MATRIX_COLUMNS + 11] = {ELIDE_KEY_FN, 0, HID_KEY_LEFT},
    [4 * MATRIX_COLUMNS + 12] = {0xe7, 0, HID_KEY_DOWN},
    [4 * MATRIX_COLUMNS + 13] = {0xe4, 0, HID_KEY_RIGHT},
};

const struct elide_keymap elide_board_keymap = {
    .rows = MATRIX_ROWS,
    .columns = MATRIX_COLUMNS,
    .bindings = bindings,
};
