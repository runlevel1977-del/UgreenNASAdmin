# -*- coding: utf-8 -*-
"""Netzwerkkarte speichert Geräte und Kabel ohne Zugangsdaten."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ugreen_app.network_map_paths import data_root, set_data_root
from ugreen_app.network_map_store import (
    add_cable,
    load_network,
    load_network_state,
    normalize_network,
    save_network,
)


class TestNetworkMapStore(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self._previous_root = data_root()
        except RuntimeError:
            self._previous_root = None

    def tearDown(self) -> None:
        if self._previous_root is not None:
            set_data_root(self._previous_root)

    def test_normalize_drops_credentials(self) -> None:
        raw = {
            "devices": [
                {
                    "id": "nas1",
                    "kind": "nas",
                    "name": "Wohnzimmer",
                    "model": "DXP4800",
                    "ip": "192.168.2.10",
                    "login_user": "admin",
                    "login_password": "secret",
                    "web_password": "web-secret",
                    "users": [{"username": "admin", "password": "abc"}],
                }
            ],
            "cables": [],
        }
        data = normalize_network(raw)
        device = data["devices"][0]
        self.assertEqual(device["name"], "Wohnzimmer")
        self.assertEqual(device["ip"], "192.168.2.10")
        for key in (
            "login_user",
            "login_password",
            "web_password",
            "users",
            "password",
        ):
            self.assertNotIn(key, device)

    def test_save_and_load_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            set_data_root(root)
            data = normalize_network(
                {
                    "devices": [
                        {"id": "a", "kind": "nas", "name": "NAS", "ip": "10.0.0.2"},
                        {
                            "id": "b",
                            "kind": "router",
                            "name": "Router",
                            "ip": "10.0.0.1",
                        },
                    ]
                }
            )
            cable = add_cable(data, "a", "b")
            self.assertIsNotNone(cable)
            save_network(data)
            loaded = load_network()
            self.assertEqual(len(loaded["devices"]), 2)
            self.assertEqual(len(loaded["cables"]), 1)
            saved = json.loads((root / "network_map.json").read_text(encoding="utf-8"))
            blob = json.dumps(saved)
            self.assertNotIn("password", blob)
            self.assertNotIn("login_", blob)

    def test_cluster_center_offset_puts_group_in_the_middle(self) -> None:
        from ugreen_app.mixin_network_map import CARD_H, CARD_W, cluster_center_offset

        devices = [
            {"x": 241.0, "y": 165.0},
            {"x": 848.0, "y": 323.0},
        ]
        view_w, view_h = 1400.0, 800.0
        ox, oy = cluster_center_offset(devices, view_w, view_h)
        min_x = 241.0 + ox
        max_x = 848.0 + CARD_W + ox
        min_y = 165.0 + oy
        max_y = 323.0 + CARD_H + oy
        self.assertAlmostEqual((min_x + max_x) / 2.0, view_w / 2.0)
        self.assertAlmostEqual((min_y + max_y) / 2.0, view_h / 2.0)
        ox2, oy2 = cluster_center_offset(devices, 1800.0, 1000.0)
        self.assertAlmostEqual(
            (241.0 + ox2 + 848.0 + CARD_W + ox2) / 2.0, 900.0
        )
        self.assertAlmostEqual(
            (165.0 + oy2 + 323.0 + CARD_H + oy2) / 2.0, 500.0
        )

    def test_handbook_and_start_tab_keys(self) -> None:
        from ugreen_app.handbook_nav import TAB_HANDBOOK_CHAPTER
        from ugreen_app.mixin_handbook_tab import _NOTEBOOK_TAB_KEYS
        from ugreen_app.mixin_pro_drawer import PRO_TAB_INDEX
        from ugreen_app.mixin_qnap_smb import _N2N_TAB_INDEX

        self.assertEqual(_NOTEBOOK_TAB_KEYS[0], "network_map")
        self.assertEqual(_NOTEBOOK_TAB_KEYS[1], "dashboard")
        self.assertEqual(TAB_HANDBOOK_CHAPTER["network_map"], "6")
        self.assertEqual(TAB_HANDBOOK_CHAPTER["dashboard"], "7")
        self.assertEqual(TAB_HANDBOOK_CHAPTER["login_track"], "15")
        self.assertEqual(_N2N_TAB_INDEX, 4)
        self.assertEqual(PRO_TAB_INDEX, 17)

    def test_normalize_ignores_wrong_device_container(self) -> None:
        data = normalize_network({"devices": 5, "cables": "x"})
        self.assertEqual(data["devices"], [])
        self.assertEqual(data["cables"], [])

    def test_unreadable_file_is_quarantined(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            set_data_root(root)
            broken = root / "network_map.json"
            broken.write_bytes(b"\xff\xfe not utf-8")
            data, ok = load_network_state()
            self.assertFalse(ok)
            self.assertEqual(data["devices"], [])
            self.assertFalse(broken.exists())
            self.assertTrue((root / "network_map.json.unreadable").exists())

    def test_cluster_stays_reachable_when_larger_than_view(self) -> None:
        from ugreen_app.mixin_network_map import VIEW_PAD, cluster_center_offset

        devices = [
            {"x": 80.0, "y": 80.0},
            {"x": 1800.0, "y": 80.0},
        ]
        ox, oy = cluster_center_offset(devices, 800.0, 600.0)
        self.assertGreaterEqual(80.0 + ox, VIEW_PAD)
        self.assertGreaterEqual(80.0 + oy, VIEW_PAD)

    def test_next_device_position_avoids_overlap(self) -> None:
        from ugreen_app.mixin_network_map import next_device_position

        devices = [
            {"x": 80.0, "y": 80.0},
            {"x": 280.0, "y": 80.0},
        ]
        x, y = next_device_position(devices)
        self.assertNotEqual((x, y), (80.0, 80.0))
        self.assertNotEqual((x, y), (280.0, 80.0))
