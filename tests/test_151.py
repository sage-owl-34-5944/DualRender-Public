"""Fast, isolated checks for deployment security and adapter decisions."""
from pathlib import Path
from types import SimpleNamespace as NS
import io
import tempfile
import unittest
from unittest.mock import patch
from dualrender import bootstrap, deploy
class DeployTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.file=Path(t.name)/'Worker.exe'
        self.file.write_bytes(b'inert')
        self.o=bootstrap.Offer('169.254.44.12',8765,self.file)
    def test_apipa_dhcp_static_no_address(self):
        rows=[dict(name='Ethernet',index=1,auto=True,ips=['169.254.44.12','127.0.0.1']),
              dict(name='Ethernet2',index=2,auto=True,ips=['192.168.1.20']),
              dict(name='Ethernet3',index=3,auto=False,ips=['10.0.0.5']),
              dict(name='Ethernet4',index=4,auto=True,ips=[])]
        a=deploy.candidates(rows)
        self.assertEqual([x[1] for x in a],['169.254.44.12','192.168.1.20','10.0.0.5'])
        self.assertEqual([x[2] for x in a[:2]],['APIPA','DHCP'])
        self.assertFalse(deploy.candidates(rows[-1:]))
        self.assertTrue(deploy.reason([]))
        self.assertTrue(deploy.reason([dict(auto=False,ips=[])]))
    def test_alias_only_when_exact_ipv4(self):
        with patch.object(deploy.socket,'getaddrinfo',return_value=[(0,0,0,'',('169.254.44.12',8765))]):
            self.assertEqual(deploy.alias_for('dr-abc.local.','169.254.44.12',8765),'http://dr-abc.local:8765')
        with patch.object(deploy.socket,'getaddrinfo',return_value=[(0,0,0,'',('169.254.44.13',8765))]):
            self.assertFalse(deploy.alias_for('dr-abc.local.','169.254.44.12',8765))
        with patch.object(deploy.socket,'getaddrinfo',side_effect=OSError):
            self.assertFalse(deploy.alias_for('dr-abc.local.','169.254.44.12',8765))
        self.assertFalse(deploy.alias_for('example.com','169.254.44.12',8765))
    def test_rate_limit_lockout(self):
        o=self.o
        wrong='000000' if o.code!='000000' else '111111'
        for i in range(5):
            with patch.object(bootstrap.time,'monotonic',return_value=o.until-600+i*3):
                self.assertEqual(o.submit('169.254.1.5',o.token,wrong),403)
                if i!=4:
                    self.assertEqual(o.submit('169.254.1.6',o.token,wrong),429)
        self.assertEqual(o.state,'locked')
        self.assertFalse(o.take('169.254.1.5'))
    def test_denial_revoke(self):
        o=self.o
        self.assertEqual(o.submit('169.254.1.5',o.token,o.code),200)
        self.assertFalse(o.take('169.254.1.5'))
        o.approve(False)
        self.assertTrue(o.event.is_set())
        self.assertFalse(o.take('169.254.1.5'))
        co=NS(offer=o)
        bootstrap.revoke(co)
        self.assertIsNone(co.offer)
        self.assertEqual(o.state,'revoked')
    def test_host_header_cors_and_public_peer_rejected(self):
        o=self.o
        co=NS(offer=o)
        h=NS(server=NS(server_address=(o.ip,o.port)),client_address=('169.254.2.5',1200),
             headers={'Host':'evil.invalid'},path='/',command='GET',
             js=lambda payload,status:status)
        self.assertEqual(bootstrap.serve(h,co),403)
        h.headers={'Host':f'{o.ip}:{o.port}','Origin':'http://evil.invalid'}
        self.assertEqual(bootstrap.serve(h,co),403)
        h.headers={'Host':f'{o.ip}:{o.port}'}
        h.client_address=('8.8.8.8',1200)
        self.assertEqual(bootstrap.serve(h,co),404)
    def test_wrong_network_binding_rejected(self):
        h=NS(server=NS(server_address=('169.254.44.13',8765)),client_address=('169.254.2.5',1200),js=lambda p,s:s)
        self.assertEqual(bootstrap.serve(h,NS(offer=self.o)),404)
    def test_firewall_rule_rejects_public_address(self):
        self.assertEqual(deploy.rule_name(8765),'DualRender-Deploy-TCP8765')
        with self.assertRaises(ValueError):
            deploy.allow_inbound('8.8.8.8',8765,'Ethernet')
        with self.assertRaises(ValueError):
            deploy.allow_inbound('192.168.1.5',0,'Ethernet')
    def test_browser_approval_is_not_device_pairing(self):
        o=self.o
        self.assertEqual(o.submit('169.254.1.5',o.token,o.code),200)
        o.approve(True)
        self.assertTrue(o.take('169.254.1.5'))
        self.assertFalse(o.take('169.254.1.5'))
        self.assertEqual(o.state,'used')
        self.assertFalse(hasattr(o,'render_key'))
if __name__=='__main__': unittest.main()
