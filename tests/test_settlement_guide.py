import unittest
from receipt_calendar_matcher.settlement_guide import guide


class GuideTest(unittest.TestCase):
    def test_split_and_conflicts(self):
        item = dict(kind='receipt', id='receipt:a', name='Grab_test',
                    fields=dict(Date='2025-01-01', Net=30, Currency='THB'))
        cards = [{'Card Date':'2025-01-01','Currency':'THB','Card Merchant':'GRAB','Card Source':'Test',
                  'Compare Status':'Decide','Card Net':x,'id':str(x)} for x in [10,20]]
        self.assertEqual(guide([item],cards,{})[0]['status'],'분할 후보')
        self.assertEqual(guide([item,item],cards,{})[0]['links'],[])
        cards[0]['Compare Status']='Preauth'
        self.assertFalse(guide([item],cards,{})[0]['links'])
        item['fields']['Decision']='Hold'
        self.assertEqual(guide([item],cards,{})[0]['status'],'기존 판단')
