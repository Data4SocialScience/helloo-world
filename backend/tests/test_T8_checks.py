from dataclasses import replace

import pytest

from app.guidance.checks import check_blocks
from tests.test_T8_gate import Reader, blocks, gate


@pytest.mark.parametrize(
    "proposal",
    [
        blocks[:-1],
        blocks[::-1],
        blocks + blocks,
        (replace(blocks[0], text="A."), blocks[1]),
        (replace(blocks[0], version="other"), blocks[1]),
        (replace(blocks[0], claim="other"), blocks[1]),
    ],
)
def test_F02_AC09_F02_AC10_exact(proposal):
    chosen = gate(Reader()).selected
    assert chosen is not None
    assert check_blocks(chosen, proposal) is None
    assert check_blocks(chosen, blocks) == blocks
