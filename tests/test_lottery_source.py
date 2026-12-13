"""Optional phone/desktop label on live lottery winners and seats.

The label is present only when the connected node sends source. It does not
change who is in the draw.
"""

from pathlib import Path

from fastapi.testclient import TestClient

from explorer.api import create_app
from explorer.db import Database
from explorer.indexer import Indexer
from explorer.queries import Queries

ROOT = Path(__file__).resolve().parent.parent
BANNED = ("earn", "yield", "apy", "profit", "guaranteed")


class _Wallet:
    connected = True

    def __init__(self, info, nodes):
        self.info = info
        self.nodes = nodes

    def try_call(self, method, *params, default=None):
        if method == "getlotteryinfo":
            return self.info
        if method == "getactivenodes":
            return self.nodes
        return default


def _lottery(tmp_path: Path, info, nodes):
    db = Database(tmp_path / "t.db")
    rpc = _Wallet(info, nodes)
    client = TestClient(create_app(Queries(db), Indexer(db, rpc), rpc))
    payload = client.get("/api/lottery").json()
    db.close()
    return payload


def test_source_omitted_when_node_does_not_send_it(tmp_path: Path):
    payload = _lottery(
        tmp_path,
        {"active_nodes": 2, "stamped_handles": ["alice", "bob"], "winners": ["aa", "bb"], "rewards": [1, 2]},
        [
            {"id": "aa", "xaccount": "alice"},
            {"id": "bb", "xaccount": "bob"},
        ],
    )
    assert payload["active_count"] == 2
    assert payload["active_handles"] == ["alice", "bob"]
    assert payload["winner_handles"] == ["alice", "bob"]
    assert payload["sources"] == {"by_handle": {}, "by_id": {}}
    for node in payload["nodes"]:
        assert "source" not in node


def test_source_is_a_label_on_winners_and_seats(tmp_path: Path):
    payload = _lottery(
        tmp_path,
        {
            "active_nodes": 2,
            "stamped_handles": ["alice", "bob"],
            "winners": ["aa", "bb"],
            "rewards": [5, 6],
            "winner_count": 2,
            "tip_seats": [
                {"id": "aa", "handle": "alice", "verified": True, "source": "phone"},
                {"id": "bb", "handle": "bob", "verified": True},
            ],
            "tip_line": [
                {"id": "cc", "handle": "cara", "source": " Desktop "},
                {"id": "dd", "handle": "dee", "source": "tablet"},
            ],
        },
        [
            {"id": "aa", "xaccount": "alice", "source": "phone"},
            {"id": "bb", "xaccount": "bob"},
        ],
    )
    assert payload["active_count"] == 2
    assert payload["active_handles"] == ["alice", "bob"]
    assert payload["winner_handles"] == ["alice", "bob"]
    assert payload["nodes"][0] == {"xaccount": "alice", "source": "phone"}
    assert payload["nodes"][1] == {"xaccount": "bob"}
    assert payload["sources"]["by_handle"]["alice"] == "phone"
    assert payload["sources"]["by_handle"]["cara"] == "desktop"
    assert "bob" not in payload["sources"]["by_handle"]
    assert "dee" not in payload["sources"]["by_handle"]
    assert payload["sources"]["by_id"]["aa"] == "phone"
    assert payload["sources"]["by_id"]["cc"] == "desktop"
    assert "bb" not in payload["sources"]["by_id"]
    assert "dd" not in payload["sources"]["by_id"]


def test_active_node_source_used_when_seats_omit_it(tmp_path: Path):
    payload = _lottery(
        tmp_path,
        {"active_nodes": 1, "stamped_handles": ["alice"], "winners": ["aa"]},
        [{"id": "aa", "xaccount": "alice", "source": "desktop"}],
    )
    assert payload["winner_handles"] == ["alice"]
    assert payload["nodes"] == [{"xaccount": "alice", "source": "desktop"}]
    assert payload["sources"]["by_id"]["aa"] == "desktop"
    assert payload["sources"]["by_handle"]["alice"] == "desktop"


def test_ui_shows_neutral_badge_only_when_source_is_present():
    js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    css = (ROOT / "web" / "css" / "app.css").read_text(encoding="utf-8")
    assert "function sourceBadge" in js
    start = js.index("function sourceBadge")
    end = js.index("\nfunction ", start + 1)
    badge_fn = js[start:end]
    line_start = js.index("function withSource")
    line_end = js.index("\nfunction ", line_start + 1)
    with_source = js[line_start:line_end]
    esc_start = js.index("function esc")
    esc_fn = js[esc_start:js.index("\nfunction ", esc_start + 1)]
    card = js[js.index("function lotteryCard"): js.index("function tickCountdown")]
    seats = js[js.index("async function pageLottery"): js.index("async function pageRich")]
    assert "withSource(" in card
    assert "withSource(" in seats
    assert "sourceBadge(" in with_source
    assert "entrySource(" in card
    assert "entrySource(" in seats
    assert ".badge.source" in css
    for word in BANNED:
        assert word not in badge_fn.lower()
        assert word not in with_source.lower()
        assert word not in css[css.index(".badge.source"): css.index(".badge.source") + 400].lower()
    script = esc_fn + "\n" + badge_fn + "\n" + with_source + """
const cases = [
  [null, ""],
  ["", ""],
  ["phone", "phone"],
  ["desktop", "desktop"],
  [" Phone ", "phone"],
  ["tablet", ""],
  ["phone<script>", ""],
];
for (const [input, expectText] of cases) {
  const html = sourceBadge(input);
  if (!expectText) {
    if (html !== "") throw new Error("expected empty for " + JSON.stringify(input) + " got " + html);
    if (withSource("<a>@a</a>", input) !== "<a>@a</a>") throw new Error("withSource changed absent row");
  } else {
    if (!html.includes("badge source")) throw new Error("missing badge for " + input);
    if (!html.includes(">" + expectText + "<")) throw new Error("label " + html);
    if (html.includes("<script")) throw new Error("unescaped");
    const wrapped = withSource("<a>@a</a>", input);
    if (!wrapped.includes("who-line") || !wrapped.includes(expectText)) throw new Error(wrapped);
  }
}
if (withSource("<a>@a</a>", "") !== "<a>@a</a>") throw new Error("empty source wrapped");
"""
    import shutil
    import subprocess
    node = shutil.which("node")
    assert node, "node is required to check the badge"
    ran = subprocess.run([node, "-e", script], capture_output=True, text=True)
    assert ran.returncode == 0, ran.stderr or ran.stdout
