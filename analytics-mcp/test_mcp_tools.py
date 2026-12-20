"""Exercise the MCP registry, advertised JSON schemas and actual handlers offline."""
import unittest
import json
from datetime import date
from unittest.mock import patch
from contextlib import ExitStack
import httpx
import analytics as a
import advanced as v
import server
import purchases as p
from test_analytics import group, txn

START, END = '2024-09-01', '2024-11-30'
PERIOD = {'start': START, 'end': END}
# Explicit names make new or missing tools visible to both tests and auditors.
CALLS = {
    'get_financial_overview': {},
    'get_monthly_summary': PERIOD,
    'get_category_breakdown': PERIOD,
    'compare_periods': {'start_a': START, 'end_a': END, 'start_b': START, 'end_b': END},
    'detect_subscriptions': PERIOD,
    'detect_unusual_spending': PERIOD,
    'get_cashflow_forecast': {},
    'get_budget_performance': PERIOD,
    'get_spending_classification': PERIOD,
    'get_refund_adjusted_summary': PERIOD,
    'get_merchant_breakdown': PERIOD,
    'get_net_worth': {},
    'get_balance_history': {'months': 3},
    'get_financial_health_score': {},
    'get_recurring_cashflow_forecast': {},
    'get_data_quality': PERIOD,
    'recommend_budget': {'monthly_funding': '500', 'savings_target_pct': '20', 'irregular_reserve': '0'},
    'get_transactions': PERIOD,
    'get_purchase_history': PERIOD,
    'compare_product_prices': {**PERIOD, 'barcode': '4006381333931'},
}

class MCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_registry_annotations(self):
        tools = await server.mcp.list_tools()
        self.assertEqual(set(CALLS), {t.name for t in tools})
        for tool in tools:
            with self.subTest(tool=tool.name):
                self.assertEqual(tool.annotations.model_dump(exclude_none=True), {
                    'readOnlyHint': True, 'destructiveHint': False,
                    'idempotentHint': True, 'openWorldHint': True})
                self.assertEqual(tool.inputSchema['type'], 'object')
                self.assertTrue(tool.description)

    async def test_all_handlers(self):
        groups = [group(i, txn(i, kind, value, d=f'2024-{month:02}-10'))
                  for i, (month, kind, value) in enumerate(
                      ((m, k, x) for m in (9,10,11) for k,x in [('deposit','500'),('withdrawal','100')]), 1)]
        # Never connect to a real ledger or receipt DB, even if a PAT exists.
        def transactions(s, e):
            return a.flatten([g for g in groups if s <= date.fromisoformat(g['attributes']['transactions'][0]['date'][:10]) <= e], s, e)
        with ExitStack() as stack:
            for obj, key, value in [
                (a,'today',lambda:date(2024,12,13)), (a,'transactions',transactions),
                (a,'balances',lambda:[]), (v,'config',lambda:{}),
                (v,'budget_report',lambda s,e: {'limits':[]}),
                (v,'net_worth',lambda d:{'as_of':d.isoformat(),'by_currency':{'EUR':'1200'}}),
                (v,'history',lambda m:{'points':[]}),
                (p,'history',lambda *args:{'status':'ok','count':0,'rows':[]}),
                (p,'prices',lambda *args:{'status':'ok','groups':[]}),
            ]: stack.enter_context(patch.object(obj,key,side_effect=value))
            stack.enter_context(patch.object(httpx.Client,'send',side_effect=AssertionError('unexpected network request')))
            for name,args in CALLS.items():
                with self.subTest(tool=name):
                    result=await server.mcp.call_tool(name,args)
                    self.assertIsNotNone(result)
                    # Structured output may be returned as (content, dict).
                    value=result[1] if isinstance(result,tuple) else result
                    if isinstance(value,list): value=json.loads(value[0].text)
                    self.assertIsInstance(value,dict)
                    if name=='get_transactions': self.assertEqual(value['count'],6)
                    if name=='get_purchase_history': self.assertEqual(value['count'],0)

    async def test_streamable_http_handshake(self):
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client
        app=server.mcp.streamable_http_app()
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://finance-analytics:8000') as client:
                async with streamable_http_client('http://finance-analytics:8000/mcp',http_client=client) as (read,write,_):
                    async with ClientSession(read,write) as session:
                        await session.initialize()
                        tools=await session.list_tools()
                        self.assertEqual({t.name for t in tools.tools},set(CALLS))
                        self.assertTrue(all(t.annotations.readOnlyHint for t in tools.tools))
                        with patch.object(p,'history',return_value={'status':'ok','count':0,'rows':[]}):
                            result=await session.call_tool('get_purchase_history',PERIOD)
                            self.assertFalse(result.isError)
                            self.assertEqual(json.loads(result.content[0].text)['count'],0)

    async def test_invalid_date_rejected(self):
        from mcp.server.fastmcp.exceptions import ToolError
        with self.assertRaises(ToolError):
            await server.mcp.call_tool('get_monthly_summary', {'start':END,'end':START})
