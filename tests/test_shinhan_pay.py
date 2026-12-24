import pytest
from receipt_calendar_matcher.card_import import _shinhan, ImportIssue


def test_pay_total_excludes_reversal_and_preserves_foreign_amount():
    header = "거래일 카드구분 이용카드 가맹점명 업종 승인번호 금액 매입구분 이용구분 거래통화 최초결제일자 해외이용금액 취소상태".split()
    row = ["2030.01.20 10:35", "신용", "test", "Sample", "", "001", "4000", "결제확정", "", "THB", "", "100.00", ""]
    cancel = row[:6] + ["-900", "승인취소", "", "", "", "", "취소"]
    footer = ["", "", "", "총 2건", "", "", "4000"] + [""] * 6
    grid = [header, row, cancel, footer]
    item, = _shinhan([grid])
    assert (item.transaction.currency, item.transaction.amount) == ("THB", 100)
    footer[6] = "3100"
    with pytest.raises(ImportIssue):
        _shinhan([grid])
    with pytest.raises(ImportIssue):
        _shinhan([grid[:-1]])
