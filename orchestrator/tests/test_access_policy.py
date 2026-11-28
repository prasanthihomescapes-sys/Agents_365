import os
import time
import unittest
from unittest.mock import patch
from access_policy import AccessPolicy,Principal,Denied,verified_principal,administrator

class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.p=AccessPolicy()
        self.u=Principal("u","user@example.invalid",time.time()+600)
        self.a=Principal("a","admin@example.invalid",time.time()+600)
        self.env=patch.dict(os.environ,{"AGENTS365_SUPER_ADMIN_EMAIL":self.a.email,"AGENTS365_SUPER_ADMIN_SUB":""})
        self.env.start();self.addCleanup(self.env.stop)
    def test_oidc_claims(self):
        c={"iss":"https://accounts.google.com","sub":"a","email":self.a.email,"email_verified":True,"exp":time.time()+600}
        self.assertTrue(administrator(verified_principal(c,True)))
        for changes in ({"iss":"https://evil.invalid"},{"email_verified":False},{"email_verified":"true"},{"exp":0},{"sub":""}):
            self.assertIsNone(verified_principal({**c,**changes},True))
        self.assertIsNone(verified_principal(c,False))
        with patch.dict(os.environ,{"AGENTS365_SUPER_ADMIN_SUB":"other"}):
            self.assertFalse(administrator(verified_principal(c,True)))
    def test_guest_and_test_cannot_approve(self):
        with self.assertRaises(Denied):self.p.request(None,"s")
        rid=self.p.request(self.u,"s")
        with self.assertRaises(Denied):self.p.decide(self.u,rid,True)
        with self.assertRaises(Denied):self.p.pending(self.u)
        with self.assertRaises(Denied):self.p.claim()
        with self.assertRaises(Denied):
            with self.p.activate(self.u,"s",rid):pass
    def test_session_binding_and_single_use(self):
        rid=self.p.request(self.u,"s")
        self.p.decide(self.a,rid,True)
        with self.assertRaises(Denied):
            with self.p.activate(self.u,"wrong",rid):pass
        with self.assertRaises(Denied):
            with self.p.activate(self.a,"s",rid):pass
        with self.p.activate(self.u,"s",rid):
            self.assertEqual(self.p.claim(),rid)
            self.assertTrue(self.p.valid(rid))
            with self.assertRaises(Denied):self.p.claim()
        self.assertFalse(self.p.valid(rid))
        with self.assertRaises(Denied):
            with self.p.activate(self.u,"s",rid):pass
    def test_revocation_and_expiry(self):
        rid=self.p.request(self.u,"s")
        self.p.decide(self.a,rid,True)
        with self.p.activate(self.u,"s",rid):
            self.p.claim()
            self.p.revoke(self.a,rid)
            self.assertFalse(self.p.valid(rid))
        rid=self.p.request(self.u,"s")
        self.p.decide(self.a,rid,True)
        with patch("access_policy.time.time",return_value=time.time()+301):
            with self.assertRaises(Denied):
                with self.p.activate(self.u,"s",rid):pass
    def test_logout_and_restart_fail_closed(self):
        rid=self.p.request(self.u,"s")
        self.p.decide(self.a,rid,True)
        self.p.logout(self.u,"s")
        with self.assertRaises(Denied):
            with self.p.activate(self.u,"s",rid):pass
        fresh=AccessPolicy()
        with self.assertRaises(Denied):
            with fresh.activate(self.u,"s",rid):pass
    def test_rejected_request_not_usable(self):
        rid=self.p.request(self.u,"s")
        self.p.decide(self.a,rid,False)
        self.assertEqual(self.p.status(self.u,"s",rid),"rejected")
        with self.assertRaises(Denied):
            with self.p.activate(self.u,"s",rid):pass
