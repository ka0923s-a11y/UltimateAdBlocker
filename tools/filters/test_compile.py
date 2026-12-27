"""Tests for the filter compiler. Run: python3 -m unittest discover tools/filters"""
import unittest
import re

import compile as c


def compile_lines(*lines, network=True, cosmetic=True):
    rules = c.Rules()
    c.parse_list("\n".join(lines), rules, network, cosmetic)
    return c.emit(rules), rules.skipped


class NetworkRules(unittest.TestCase):
    def one(self, line):
        out, skipped = compile_lines(line)
        self.assertEqual(len(out), 1, f"{line!r} → {out} skipped={skipped}")
        return out[0]

    def test_host_anchor_and_separator(self):
        r = self.one("||ads.example.com^")
        self.assertEqual(r["trigger"]["url-filter"], r"^[^:]+://+([^:/]+\.)*ads\.example\.com[/:]")
        self.assertEqual(r["action"]["type"], "block")

    def test_wildcard_and_path(self):
        self.assertEqual(self.one("/banner/*/ad.js")["trigger"]["url-filter"], r"/banner/.*/ad\.js")

    def test_bare_host_becomes_whole_host_rule(self):
        r = self.one("bad-host.example")
        self.assertEqual(r["trigger"]["url-filter"], r"^[^:]+://+([^:/]+\.)*bad-host\.example[/:]")

    def test_duplicate_network_rules_are_emitted_once(self):
        out, _ = compile_lines("||ads.example^", "||ads.example^")
        self.assertEqual(len([r for r in out if r["action"]["type"] == "block"]), 1)

    def test_exact_duplicate_after_ignore_is_preserved(self):
        block = {"trigger": {"url-filter": "tracker"}, "action": {"type": "block"}}
        important = {"trigger": {"url-filter": "tracker"}, "action": {"type": "block"}, "_important": True}
        exception = {"trigger": {"url-filter": "tracker"}, "action": {"type": "ignore-previous-rules"}}
        rules = c.Rules()
        rules.block.extend([dict(block), important])
        rules.allow.append(exception)
        out = c.emit(rules)
        self.assertEqual([r["action"]["type"] for r in out], ["block", "ignore-previous-rules", "block"])

    def test_exact_duplicate_without_intervening_ignore_is_dropped(self):
        block = {"trigger": {"url-filter": "tracker"}, "action": {"type": "block"}}
        important = {"trigger": {"url-filter": "tracker"}, "action": {"type": "block"}, "_important": True}
        rules = c.Rules()
        rules.block.extend([dict(block), important])
        out = c.emit(rules)
        self.assertEqual([r["action"]["type"] for r in out], ["block"])

    def test_bare_host_subsumes_more_specific_rules(self):
        rules = c.Rules()
        c.parse_list("||example.com^\n||sub.example.com^\n||example.com/tracker.js\n||other.example^", rules, True, False)
        c.prune_subsumed_host_rules(rules)
        self.assertEqual(len(rules.block), 2)
        self.assertEqual(rules.skipped["subsumed-by-host-rule"], 2)

    def test_navigation_block_is_not_subsumed_by_host_rule(self):
        rules = c.Rules()
        c.parse_list("||example.com^\n||example.com^$document", rules, True, False)
        c.prune_subsumed_host_rules(rules)
        self.assertEqual(len(rules.block), 2)
        self.assertEqual(rules.skipped["subsumed-by-host-rule"], 0)

    def test_denyallow_expands_to_host_exceptions(self):
        out, _ = compile_lines("*$script,denyallow=cdn.example,domain=site.example")
        blocks = [r for r in out if r["action"]["type"] == "block"]
        exceptions = [r for r in out if r["action"]["type"] == "ignore-previous-rules"]
        self.assertEqual(len(blocks), 1)
        self.assertEqual(len(exceptions), 1)
        self.assertIn("cdn\.example", exceptions[0]["trigger"]["url-filter"])
        self.assertEqual(exceptions[0]["trigger"]["if-domain"], ["*site.example"])

    def test_badfilter_removes_the_matching_rule(self):
        filtered = c.apply_badfilters(["/fuckadblock.js\n/fuckadblock.js$badfilter"])[0]
        self.assertNotIn("fuckadblock", filtered)
        target = c.badfilter_target("||ads.example^$script,badfilter")
        self.assertEqual(target, "||ads.example^$script")

    def test_start_and_end_anchors(self):
        self.assertEqual(self.one("|https://x.com/ad|")["trigger"]["url-filter"], r"^https://x\.com/ad$")

    def test_third_party_and_types(self):
        t = self.one("||t.com^$third-party,script,image")["trigger"]
        self.assertEqual(t["load-type"], ["third-party"])
        self.assertEqual(t["resource-type"], ["image", "script"])

    def test_first_party(self):
        self.assertEqual(self.one("||t.com^$~third-party")["trigger"]["load-type"], ["first-party"])

    def test_pure_strict_third_party_block_uses_safe_weak_approximation(self):
        self.assertEqual(self.one("||t.com^$strict3p")["trigger"]["load-type"], ["third-party"])
        out, skipped = compile_lines("@@||t.com^$strict3p")
        self.assertEqual(out, [])
        self.assertEqual(skipped["option:strict-third"], 1)

    def test_negated_type_is_complement(self):
        types = self.one("||t.com^$~script")["trigger"]["resource-type"]
        self.assertNotIn("script", types)
        self.assertIn("image", types)

    def test_subdocument_is_child_frame_document(self):
        t = self.one("||t.com^$subdocument")["trigger"]
        self.assertEqual(t["resource-type"], ["document"])
        self.assertEqual(t["load-context"], ["child-frame"])

    def test_popunder_uses_webkit_popup_resource_type(self):
        out, _ = compile_lines("||popunder.example^$popunder")
        self.assertEqual(len(out), 1)
        for rule in out:
            self.assertEqual(rule["trigger"]["resource-type"], ["popup"])
            self.assertEqual(rule["trigger"]["load-context"], ["top-frame"])


    def test_host_popup_rule_does_not_overmatch_wrapper_query_configuration(self):
        out, _ = compile_lines("||popads.example^$popup")
        filters = [r["trigger"]["url-filter"] for r in out]
        self.assertEqual(filters, [r"^[^:]+://+([^:/]+\.)*popads\.example[/:]"])
        self.assertTrue(all(r["trigger"]["resource-type"] == ["popup"] for r in out))
        matcher = re.compile(filters[0], re.I)
        self.assertTrue(matcher.search("https://popads.example/ad"))
        self.assertTrue(matcher.search("https://sub.popads.example/ad"))
        self.assertFalse(matcher.search("https://notpopads.example/ad"))
        # A player/watch popup may legitimately carry an ad or measurement URL
        # in its configuration. Nested redirect wrappers are decoded and judged
        # by the MAIN-world navigation hook instead of broad static regexes.
        self.assertFalse(matcher.search("https://site.example/player?x9q=https%3A%2F%2Fpopads.example%2Fad"))

    def test_bare_host_rule_keeps_direct_popup_variant(self):
        out, _ = compile_lines("||popads.example^\n||popads.example^$popup")
        popup_filters = [r["trigger"]["url-filter"] for r in out if r["trigger"].get("resource-type") == ["popup"]]
        self.assertEqual(popup_filters, [r"^[^:]+://+([^:/]+\.)*popads\.example[/:]"])

    def test_direct_popup_rule_preserves_party_scope(self):
        out, _ = compile_lines("||popads.example^$popup,third-party")
        self.assertEqual(len(out), 1)
        direct = out[0]["trigger"]
        self.assertEqual(direct["load-type"], ["third-party"])

    def test_document_popup_combination_stays_top_frame_only(self):
        out, _ = compile_lines("||popupdoc.example^$document,popup")
        self.assertEqual(len(out), 1)
        trigger = out[0]["trigger"]
        self.assertEqual(trigger["resource-type"], ["document", "popup"])
        self.assertEqual(trigger["load-context"], ["top-frame"])
        self.assertTrue(trigger["url-filter"].startswith("^[^:]+://"))

    def test_popup_combined_with_script_preserves_both_types(self):
        rule = self.one("||ads.example/popup.js$script,popup")["trigger"]
        self.assertEqual(rule["resource-type"], ["popup", "script"])
        self.assertNotIn("load-context", rule)

    def test_negated_document_and_popup_are_type_complements(self):
        rule = self.one("||anti.example^$~doc,~popup")["trigger"]
        self.assertNotIn("document", rule["resource-type"])
        self.assertNotIn("popup", rule["resource-type"])
        self.assertIn("script", rule["resource-type"])

    def test_options_are_not_confused_by_regex_dollar(self):
        line = r"*$script,domain=/^vivicomi\d+\.info$/"
        out, skipped = compile_lines(line)
        self.assertEqual(out, [])
        self.assertEqual(skipped["regex-domain-option"], 1)

    def test_domain_option(self):
        t = self.one("||t.com^$domain=a.com|b.org")["trigger"]
        self.assertEqual(t["if-domain"], ["*a.com", "*b.org"])

    def test_negated_domains_become_unless(self):
        self.assertEqual(self.one("||t.com^$domain=~a.com")["trigger"]["unless-domain"], ["*a.com"])

    def test_entity_wildcard_regex_does_not_match_embedded_entity_labels(self):
        import re
        regexes = c.domain_url_conditions("amazon.*")
        self.assertFalse(any(re.search(regex, "https://x.amazon.evil.com/") for regex in regexes))
        self.assertTrue(any(re.search(regex, "https://www.amazon.com/") for regex in regexes))
        self.assertTrue(any(re.search(regex, "https://www.amazon.co.uk/") for regex in regexes))

    def test_tld_wildcard_domain_uses_top_url_regex(self):
        t = self.one("||t.com^$domain=example.*")["trigger"]
        self.assertEqual(t["if-top-url"], [r"^[^:]+://+([^:/]+\.)*example\.[^/.:]+[/:]", r"^[^:]+://+([^:/]+\.)*example\.[cnoegam][a-z][a-z]?\.[a-z][a-z][/:]"])
        self.assertNotIn("if-domain", t)

    def test_underscore_is_a_noop_option(self):
        r = self.one("*$script,domain=example.com,_")
        self.assertEqual(r["trigger"]["if-domain"], ["*example.com"])

    def test_trailing_separator_matches_separator_or_end_of_url(self):
        out, _ = compile_lines("/advertisement^")
        filters = [r["trigger"]["url-filter"] for r in out]
        self.assertEqual(filters, [r"/advertisement[/:&?]", r"/advertisement$"])

    def test_mixed_network_domains_are_skipped_instead_of_overblocking(self):
        out, skipped = compile_lines("||t.com^$domain=a.com|~sub.a.com")
        self.assertEqual(out, [])
        self.assertEqual(skipped["mixed-domain-option"], 1)

    def test_document_exceptions_are_stronger_than_important_blocks(self):
        out, _ = compile_lines("||bank.com^$important", "@@||bank.com^$document")
        self.assertEqual(out[-1]["trigger"], {"url-filter": ".*", "if-domain": ["*bank.com"]})
        self.assertEqual(out[-1]["action"]["type"], "ignore-previous-rules")

    def test_empty_pattern_with_domain(self):
        t = self.one("$third-party,script,domain=site.ru")["trigger"]
        self.assertEqual(t["url-filter"], ".*")
        self.assertEqual(t["if-domain"], ["*site.ru"])

    def test_match_case(self):
        self.assertTrue(self.one("/Ad.js$match-case")["trigger"]["url-filter-is-case-sensitive"])

    def test_exceptions_go_last(self):
        out, _ = compile_lines("@@||good.com/ad.js", "||ads.com^")
        self.assertEqual([r["action"]["type"] for r in out], ["block", "ignore-previous-rules"])

    def test_document_allowlist(self):
        r = self.one("@@||bank.com^$document")
        self.assertEqual(r["trigger"], {"url-filter": ".*", "if-domain": ["*bank.com"]})
        self.assertEqual(r["action"]["type"], "ignore-previous-rules")

    def test_regex_special_chars_escaped(self):
        self.assertEqual(self.one("/ad?id=(1)")["trigger"]["url-filter"], r"/ad\?id=\(1\)")

    def test_safari_compatible_regex_is_kept(self):
        r = self.one(r"/\/ads\/[a-z]+\.js/")
        self.assertEqual(r["trigger"]["url-filter"], r"\/ads\/[a-z]+\.js")

    def test_unsupported_regex_is_skipped(self):
        out, skipped = compile_lines(r"/\/ads\/[a-z]{2}\.js/")
        self.assertEqual(out, [])
        self.assertEqual(skipped["regex"], 1)

    def test_skips(self):
        for line, reason in [
            (r"/^https:\/\/ad\/\d/", "regex"),
            ("||t.com^$redirect=unknown-custom.js", "option:redirect"),
            ("||t.com^$rewrite=abp-resource:blank-js", "option:rewrite"),
            ("||t.com^$csp=script-src 'none'", "option:csp"),
            ("||реклама.рф^", "non-ascii"),
            ("$script", "too-generic"),
        ]:
            out, skipped = compile_lines(line)
            self.assertEqual(out, [], line)
            self.assertEqual(skipped[reason], 1, f"{line}: {skipped}")


class CosmeticRules(unittest.TestCase):
    def test_generic_batched(self):
        out, _ = compile_lines("##.ad", "##.banner")
        self.assertEqual(out, [{"trigger": {"url-filter": ".*"}, "action": {"type": "css-display-none", "selector": ".ad, .banner"}}])

    def test_domain_specific(self):
        out, _ = compile_lines("a.com,b.com##.ad")
        self.assertEqual(out[0]["trigger"], {"url-filter": ".*", "if-domain": ["*a.com", "*b.com"]})

    def test_only_exclusions(self):
        out, _ = compile_lines("~a.com##.ad")
        self.assertEqual(out[0]["trigger"], {"url-filter": ".*", "unless-domain": ["*a.com"]})

    def test_mixed_domains_keep_the_excluded_subdomain(self):
        out, _ = compile_lines("a.com,~sub.a.com##.ad")
        self.assertEqual(out[0]["trigger"]["unless-domain"], ["*sub.a.com"])
        self.assertIn("a\\.com[/:]", out[0]["trigger"]["url-filter"])

    def test_generic_with_exception(self):
        out, _ = compile_lines("##.ad", "##.banner", "news.com#@#.ad")
        triggers = {r["action"]["selector"]: r["trigger"] for r in out}
        self.assertEqual(triggers[".banner"], {"url-filter": ".*"})
        self.assertEqual(triggers[".ad"], {"url-filter": ".*", "unless-domain": ["*news.com"]})

    def test_tld_wildcard_matches_page_url(self):
        out, _ = compile_lines("hdrezka.*##body.has-brand .promo")
        self.assertEqual(out[0]["trigger"]["url-filter"], r"^[^:]+://+([^:/]+\.)*hdrezka\.[^/.:]+[/:]")

    def test_bare_cosmetic_exception_disables_matching_rules_everywhere(self):
        out, _ = compile_lines("##.ad", "example.com##.ad", "~other.com##.ad", "#@#.ad", "example.com##.banner")
        selectors = ",".join(rule["action"].get("selector", "") for rule in out)
        self.assertNotIn(".ad", selectors)
        self.assertIn(".banner", selectors)

    def test_entity_wildcard_cosmetic_exception_is_preserved(self):
        out, _ = compile_lines("##.ad", "news.*#@#.ad")
        self.assertEqual(out[0]["trigger"]["unless-top-url"], [r"^[^:]+://+([^:/]+\.)*news\.[^/.:]+[/:]", r"^[^:]+://+([^:/]+\.)*news\.[cnoegam][a-z][a-z]?\.[a-z][a-z][/:]"])

    def test_regex_cosmetic_domain_uses_supported_top_url_regex(self):
        out, skipped = compile_lines(r"/^www\.selcuksportshd[a-z0-9-]+\.xyz$/##.banner")
        self.assertFalse(skipped)
        trigger = out[0]["trigger"]
        self.assertNotIn("if-domain", trigger)
        self.assertEqual(trigger["url-filter"], r"^[^:]+://+www\.selcuksportshd[a-z0-9-]+\.xyz[/:]")

    def test_path_cosmetic_exception_uses_top_url_regex(self):
        out, skipped = compile_lines("nijie.info/ad_log.php#@#._banner_view", "nijie.info##._banner_view")
        self.assertFalse(skipped)
        trigger = out[0]["trigger"]
        self.assertEqual(trigger["unless-top-url"], [r"^[^:]+://+([^:/]+\.)*nijie\.info/ad_log\.php"])

    def test_star_cosmetic_domain_is_generic_not_invalid_domain(self):
        out, skipped = compile_lines("*##.cookie")
        self.assertFalse(skipped)
        self.assertEqual(out[0]["trigger"], {"url-filter": ".*"})

    def test_entity_wildcard_hide_exception_uses_top_url(self):
        out, skipped = compile_lines("@@*$ghide,domain=f1stream.*|fbstream.*")
        self.assertFalse(skipped)
        trigger = out[0]["trigger"]
        self.assertNotIn("if-domain", trigger)
        self.assertTrue(any("f1stream\\." in item for item in trigger["if-top-url"]))
        self.assertTrue(any("fbstream\\." in item for item in trigger["if-top-url"]))

    def test_domain_specific_exceptions_are_grouped_per_selector(self):
        out, _ = compile_lines("a.com##.ad", "a.com##.banner", "sub.a.com#@#.ad")
        by_selector = {r["action"]["selector"]: r["trigger"] for r in out}
        self.assertEqual(by_selector[".ad"]["unless-domain"], ["*sub.a.com"])
        self.assertIn("a\.com[/:]", by_selector[".ad"]["url-filter"])
        self.assertEqual(by_selector[".banner"], {"url-filter": ".*", "if-domain": ["*a.com"]})

    def test_positive_wildcard_and_negative_exact_cosmetic_domains_are_not_dropped(self):
        out, skipped = compile_lines("vipbox.*,~vipbox.pl##.ad")
        self.assertFalse(skipped)
        self.assertIn("vipbox\.[^/.:]+[/:]", out[0]["trigger"]["url-filter"])
        self.assertEqual(out[0]["trigger"]["unless-domain"], ["*vipbox.pl"])

    def test_negative_wildcard_cosmetic_domain_is_preserved(self):
        out, _ = compile_lines("~paperpaper.*,~vk.com##.ad")
        trigger = out[0]["trigger"]
        self.assertIn("unless-top-url", trigger)
        self.assertTrue(any("paperpaper\." in item for item in trigger["unless-top-url"]))
        self.assertTrue(any("vk\.com" in item for item in trigger["unless-top-url"]))

    def test_skips_procedural_and_scriptlets(self):
        out, skipped = compile_lines("site.com##div:has-text(Ad)", "site.com##+js(nobab)", "site.com#$#.x { color: red }")
        self.assertEqual(out, [])
        self.assertEqual(skipped["procedural-selector"], 1)
        self.assertEqual(skipped["unsupported-cosmetic"], 2)

    def test_extended_css_has_is_normalized(self):
        out, _ = compile_lines("example.com#?#.box:-abp-has(> .ad)")
        self.assertEqual(out[0]["action"]["selector"], ".box:has(> .ad)")

    def test_extended_css_exception_is_normalized(self):
        rules = c.Rules()
        c.parse_list("example.com#?#.ad\nexample.com#@?#.ad", rules, False, True)
        self.assertIn(".ad", rules.hide_exceptions)

    def test_display_none_style_becomes_display_none_action(self):
        out, _ = compile_lines("example.com##.popup:style(display: none !important;)")
        self.assertEqual(out[0]["action"]["selector"], ".popup")

    def test_display_none_css_injection_becomes_element_hiding(self):
        out, _ = compile_lines("example.com#$#.popup > .inner { display: none !important; }")
        self.assertEqual(out[0]["action"]["type"], "css-display-none")
        self.assertEqual(out[0]["action"]["selector"], ".popup > .inner")

    def test_display_none_css_injection_exception_is_normalized(self):
        rules = c.Rules()
        c.parse_list("example.com#$#.ad {display:none}\nexample.com#@$#.ad {display:none}", rules, False, True)
        self.assertIn(".ad", rules.hide_exceptions)

    def test_non_hiding_css_injection_is_still_unsupported(self):
        out, skipped = compile_lines("example.com#$#body { overflow: auto !important; }")
        self.assertEqual(out, [])
        self.assertEqual(skipped["unsupported-cosmetic"], 1)

    def test_has_is_supported(self):
        out, _ = compile_lines("site.com##div:has(> .ad)")
        self.assertEqual(out[0]["action"]["selector"], "div:has(> .ad)")

    def test_nested_has_is_skipped_before_it_poisoned_a_batch(self):
        out, skipped = compile_lines("site.com##div:has(> article:has(.ad))", "site.com##.safe")
        self.assertEqual(skipped["nested-has-selector"], 1)
        self.assertEqual(out[0]["action"]["selector"], ".safe")

    def test_network_and_cosmetic_flags(self):
        out, _ = compile_lines("##.ad", "||ads.com^", network=False)
        self.assertEqual([r["action"]["type"] for r in out], ["css-display-none"])
        out, _ = compile_lines("##.ad", "||ads.com^", cosmetic=False)
        self.assertEqual([r["action"]["type"] for r in out], ["block"])



class StyleInjection(unittest.TestCase):
    def test_selector_with_a_style_block_is_skipped(self):
        out, skipped = compile_lines("site.com##.ad {display:none;}", "site.com##.promo")
        self.assertEqual(skipped["style-injection"], 1)
        self.assertEqual(out[0]["action"]["selector"], ".promo")


class HideExceptions(unittest.TestCase):
    def test_generichide_sits_between_generic_and_site_selectors(self):
        out, skipped = compile_lines("##.ad", "site.com##.promo", "@@||site.com^$generichide")
        self.assertFalse(skipped)
        self.assertEqual([r["action"]["type"] for r in out], ["css-display-none", "ignore-previous-rules", "css-display-none"])
        self.assertEqual(out[0]["action"]["selector"], ".ad")
        self.assertEqual(out[1]["trigger"], {"url-filter": ".*", "if-domain": ["*site.com"], "resource-type": ["document"]})
        self.assertEqual(out[2]["action"]["selector"], ".promo")

    def test_elemhide_comes_after_every_selector(self):
        out, _ = compile_lines("@@||site.com^$elemhide", "##.ad", "site.com##.promo")
        self.assertEqual([r["action"]["type"] for r in out], ["css-display-none", "css-display-none", "ignore-previous-rules"])

    def test_everywhere_but_one_site_counts_as_generic(self):
        out, _ = compile_lines("~other.com##.ad", "@@||site.com^$generichide")
        self.assertEqual([r["action"]["type"] for r in out], ["css-display-none", "ignore-previous-rules"])

    def test_path_pattern_matches_the_page_url(self):
        out, _ = compile_lines("##.ad", "@@||bing.com/search?$generichide")
        self.assertEqual(out[1]["trigger"], {"url-filter": r"^[^:]+://+([^:/]+\.)*bing\.com/search\?", "resource-type": ["document"]})


    def test_network_exceptions_do_not_swallow_cosmetic_rules(self):
        out, _ = compile_lines("||ads.example^", "@@||ads.example^$script", "##.ad")
        types = [r["action"]["type"] for r in out]
        self.assertEqual(types, ["block", "ignore-previous-rules", "css-display-none"])

    def test_navigation_safety_does_not_swallow_cosmetic_rules(self):
        rules = c.Rules()
        c.parse_list("||ads.example^\n||popup.example^$document\n##.ad", rules, True, True)
        out = c.emit(rules, allow_navigation=True)
        types = [r["action"]["type"] for r in out]
        self.assertEqual(types, ["block", "ignore-previous-rules", "block", "css-display-none"])
        self.assertEqual(out[1]["trigger"]["resource-type"], ["document"])
        self.assertEqual(out[2]["trigger"]["load-context"], ["top-frame"])

    def test_network_only_blocker_drops_it_without_counting_a_skip(self):
        out, skipped = compile_lines("@@||site.com^$generichide", cosmetic=False)
        self.assertEqual((out, dict(skipped)), ([], {}))


class Affinity(unittest.TestCase):
    def test_blocks_are_routed_to_their_named_slot(self):
        text = "\n".join([
            "||outside.example^",
            "!#safari_cb_affinity(privacy)",
            "||privacy.example^",
            "!#safari_cb_affinity",
            "!#safari_cb_affinity(general,privacy)",
            "||both.example^",
            "!#safari_cb_affinity",
        ])
        general = c.select_affinity_lines(text, {"general"})
        privacy = c.select_affinity_lines(text, {"privacy"})
        self.assertIn("outside.example", general)
        self.assertNotIn("||privacy.example", general)
        self.assertIn("both.example", general)
        self.assertIn("outside.example", privacy)
        self.assertIn("privacy.example", privacy)
        self.assertIn("both.example", privacy)

    def test_only_affinity_omits_unaffiliated_rules(self):
        text = "||outside.example^\n!#safari_cb_affinity(privacy)\n||inside.example^\n!#safari_cb_affinity"
        selected = c.select_affinity_lines(text, {"privacy"}, include_unaffiliated=False)
        self.assertNotIn("outside.example", selected)
        self.assertIn("inside.example", selected)

    def test_unknown_keyword_ignores_nested_block(self):
        text = "!#safari_cb_affinity(future)\n!#safari_cb_affinity(privacy)\n||hidden.example^\n!#safari_cb_affinity\n!#safari_cb_affinity\n||shown.example^"
        selected = c.select_affinity_lines(text, {"privacy"})
        self.assertNotIn("hidden.example", selected)
        self.assertIn("shown.example", selected)


class AdvancedInjections(unittest.TestCase):
    def test_compiles_domain_css_injections_and_exceptions(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text("\n".join([
                "example.com#$#body { overflow: auto !important; }",
                "example.com#$#.ad { display: none !important; }",
                "sub.example.com#@$#body { overflow: auto !important; }",
                "example.com#$?#.notice { opacity: 0 !important; }",
                "example.com#$?#.bad { remove: true; }",
            ]))
            out = c.compile_advanced_injections(Path(tmp))
        self.assertEqual(len(out), 2)
        repair = next(x for x in out if "overflow" in x["css"])
        self.assertEqual(repair["domains"], ["example.com"])
        self.assertEqual(repair["excluded"], ["sub.example.com"])
        self.assertTrue(any("opacity" in x["css"] for x in out))
        self.assertFalse(any("display: none" in x["css"] or "remove" in x["css"] for x in out))


class AdvancedScriptlets(unittest.TestCase):
    def test_parses_scriptlet_call_and_preserves_regex_escapes(self):
        parsed = c.parse_scriptlet_call("//scriptlet('set-constant', 'showModal', 'noopFunc')")
        self.assertEqual(parsed, ("set-constant", ["showModal", "noopFunc"]))
        parsed = c.parse_scriptlet_call('//scriptlet("prevent-setTimeout", "/showModal\\(\\)/", "100")')
        self.assertEqual(parsed, ("prevent-setTimeout", ["/showModal\\(\\)/", "100"]))
        self.assertIsNone(c.parse_scriptlet_call("alert(1)"))

    def test_compiles_scriptlets_with_exceptions_and_wildcard_domains(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text("\n".join([
                "example.com,wild.*#%#//scriptlet('set-cookie', 'adblock', '0')",
                "sub.example.com#@%#//scriptlet('set-cookie', 'adblock', '0')",
                "example.com,wild.*#%#//scriptlet('set-cookie', 'adblock', '0')",
                "example.com#%#alert('unsafe')",
            ]))
            out = c.compile_advanced_scriptlets(Path(tmp), include_builtin=False)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["domains"], ["example.com", "wild.*"])
        self.assertEqual(len(out[0]["scriptlets"]), 1)
        self.assertEqual(out[0]["scriptlets"][0]["name"], "set-cookie")
        self.assertEqual(out[0]["scriptlets"][0]["excluded"], ["sub.example.com"])


    def test_compiles_inline_js_with_exceptions(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text("\n".join([
                "example.com#%#(()=>{window.__ub_inline=1})();",
                "sub.example.com#@%#(()=>{window.__ub_inline=1})();",
                "example.com#%#(()=>{window.__ub_inline=1})();",
                "example.com#%#//scriptlet('set-cookie', 'x', '1')",
            ]))
            out = c.compile_advanced_inline(Path(tmp))
        self.assertEqual(len(out), 1)
        self.assertEqual(len(out[0]["scripts"]), 1)
        self.assertEqual(out[0]["scripts"][0]["excluded"], ["sub.example.com"])

    def test_ubo_scriptlet_aliases_regex_and_unclosed_url_pattern(self):
        supported = c.supported_scriptlet_names()
        self.assertEqual(
            c.parse_ubo_scriptlet_call("trusted-rpfr, 'ad', '', /player)", supported),
            ("trusted-replace-fetch-response", ["ad", "", "/player/"]),
        )
        self.assertEqual(
            c.parse_ubo_scriptlet_call("nobab)", supported),
            ("prevent-bab", []),
        )

    def test_advanced_domain_list_keeps_regex_domains_with_commas(self):
        positive, negative = c.advanced_domain_list("example.com,/^[0-9a-z]{5,8}\\.(com|net)$/,~sub.example.com")
        self.assertIn("/^[0-9a-z]{5,8}\\.(com|net)$/", positive)
        self.assertEqual(negative, ["sub.example.com"])

    def test_advanced_domain_list_supports_global_and_frame_ancestor_domains(self):
        positive, negative = c.advanced_domain_list("voe.sx>>,seriesflixhd.*>>,~chatango.com")
        self.assertEqual(positive, ["seriesflixhd.*>>", "voe.sx>>"])
        self.assertEqual(negative, ["chatango.com"])
        self.assertEqual(c.advanced_domain_list("~example.com"), (["*"], ["example.com"]))
        self.assertEqual(c.advanced_domain_list(""), (["*"], []))

    def test_ubo_environment_preprocessor_uses_mobile_safari_branches(self):
        text = "\n".join([
            "mobile.test##.yes-mobile",
            "!#if env_mobile",
            "mobile.test##.mobile",
            "!#else",
            "mobile.test##.desktop",
            "!#endif",
            "!#if env_firefox",
            "mobile.test##.firefox",
            "!#endif",
        ])
        out = c.select_environment_lines(text)
        self.assertIn("mobile.test##.mobile", out)
        self.assertNotIn("mobile.test##.desktop", out)
        self.assertNotIn("mobile.test##.firefox", out)

    def test_redirect_priority_is_removed_and_safe_media_aliases_are_blocks(self):
        for resource in ("noopjs:10", "noopmp4-1s", "noopmp3-0.1s", "noopvmap-1.0"):
            line = f"||cdn.example/ad.js$script,redirect={resource}"
            allow, rule = c.network_rule(line)
            self.assertFalse(allow)
            self.assertEqual(rule["action"]["type"], "block")

    def test_redirect_rule_is_conditional_not_a_standalone_static_block(self):
        out, skipped = compile_lines("*$script,redirect-rule=noopjs,domain=video.example")
        self.assertEqual(out, [])
        self.assertEqual(skipped["conditional-redirect-rule"], 1)

    def test_functional_redirects_are_blocks_with_surrogate_entries(self):
        allow, rule = c.network_rule("||imasdk.googleapis.com/js/sdkloader/ima3.js$script,redirect=google-ima.js,domain=video.example")
        self.assertFalse(allow)
        self.assertEqual(rule["action"]["type"], "block")
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text("||imasdk.googleapis.com/js/sdkloader/ima3.js$script,redirect=google-ima.js,domain=video.example")
            out = c.compile_advanced_surrogates(Path(tmp))
        self.assertEqual(out[0]["domains"], ["video.example"])
        self.assertIn({"name": "google-ima.js", "args": []}, out[0]["scriptlets"])

    def test_procedural_cosmetic_compilation(self):
        self.assertEqual(
            c.procedural_css_rule("html:style(overflow: auto !important;)"),
            "html { overflow: auto !important; }",
        )
        self.assertEqual(c.procedural_css_rule("div.ad:remove()"), "div.ad:remove()")
        self.assertEqual(
            c.procedural_css_rule("div:has-text(Video Ad)"),
            "div:has-text(Video Ad) { display: none !important; }",
        )
        self.assertIsNone(c.procedural_css_rule("div:others()"))
        self.assertEqual(
            c.procedural_css_rule(":xpath('//*[contains(text(),\"VPN\")]'):upward(2)"),
            ":xpath('//*[contains(text(),\"VPN\")]/../..') { display: none !important; }",
        )

    def test_html_filtering_is_compiled_as_procedural_removal(self):
        self.assertEqual(
            c.procedural_html_rule("^script:has-text(adserverDomain)"),
            "script:has-text(/adserverDomain/):remove()",
        )
        self.assertIsNone(c.procedural_html_rule("^responseheader(set-cookie)"))
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text("video.example##^script:has-text(adserverDomain)")
            out = c.compile_advanced_procedural(Path(tmp))
        self.assertEqual(out[0]["rules"][0]["css"], "script:has-text(/adserverDomain/):remove()")

    def test_adguard_procedural_style_injection_preserves_declarations(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "video.example#$?##player:has-text(Ad) { remove: true; }\n"
                "video.example#$?##modal form:upward(#modal) { display: none!important; }"
            )
            out = c.compile_advanced_procedural(Path(tmp))
        css = [rule["css"] for rule in out[0]["rules"]]
        self.assertIn("#player:has-text(Ad) { remove: true; }", css)
        self.assertIn("#modal form:upward(#modal) { display: none!important; }", css)

    def test_style_injection_remove_actions_and_procedural_regular_injections(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "video.example#$?#style[id=anti-adblock] { remove: true; }\n"
                "video.example#$#.player:has-text(Ad) { visibility: hidden !important; }\n"
                "video.example#$?#body { overflow: auto !important; }"
            )
            out = c.compile_advanced_procedural(Path(tmp))
        css = [rule["css"] for rule in out[0]["rules"]]
        self.assertIn("style[id=anti-adblock] { remove: true; }", css)
        self.assertIn(".player:has-text(Ad) { visibility: hidden !important; }", css)
        self.assertNotIn("body { overflow: auto !important; }", css)

    def test_removeparam_compilation_exports_simple_document_rules(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "$removeparam=gclid\n"
                "||reddit.com^$doc,removeparam=ref\n"
                "||api.example.com^$script,removeparam=not_document\n"
                "@@||web.archive.org/*/http$removeparam"
            )
            out = c.compile_advanced_removeparams(Path(tmp))
        self.assertIn("gclid", out["global"])
        reddit = next(entry for entry in out["regex"] if entry["pattern"] == "^ref=")
        self.assertEqual(reddit["types"], ["document"])
        self.assertEqual(reddit["target"], r"^[^:]+://+([^:/]+\.)*reddit\.com[/:]")
        self.assertNotIn("api.example.com", [site["domain"] for site in out["sites"]])
        self.assertEqual(out["exceptions"], [])
        self.assertTrue(any(entry.get("bare") and entry.get("targetHost") == "web.archive.org" for entry in out["exceptionEntries"]))

    def test_regex_removeparam_compilation_preserves_video_scopes(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "||content.uplynk.com/api/*&ad=$xhr,removeparam=/^ad/,domain=abcnews.go.com\n"
                "||reddit.com^$doc,removeparam=/web_only=/\n"
                "||control.kochava.com^$removeparam=/^utm_/\n"
                "||api.example.com^$script,removeparam=/invalid(/\n"
            )
            out = c.compile_advanced_removeparams(Path(tmp))
        entries = {(entry["pattern"], tuple(entry["types"])): entry for entry in out["regex"]}
        video = entries[("^ad", ("fetch",))]
        self.assertIn("content\\.uplynk\\.com/api/", video["target"])
        self.assertEqual(video["domains"], ["abcnews.go.com"])
        self.assertEqual(entries[("web_only=", ("document",))]["target"], r"^[^:]+://+([^:/]+\.)*reddit\.com[/:]")
        self.assertEqual(entries[("^utm_", ())]["types"], [])
        self.assertEqual(len(entries), 3)

    def test_removeparam_exceptions_are_scoped_not_host_wide(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "@@||che168.com^$xhr,removeparam=s_cid\n"
                "@@||web.archive.org/*/http$removeparam\n"
                "@@||archive.*/http$removeparam,doc,to=archive.fo"
            )
            out = c.compile_advanced_removeparams(Path(tmp))
        self.assertEqual(out["exceptions"], [])
        entries = out["exceptionEntries"]
        self.assertEqual(len(entries), 3)
        exact = entries[0]
        self.assertEqual(exact["pattern"], "^s_cid=")
        self.assertEqual(exact["types"], ["fetch"])
        self.assertNotIn("bare", exact)
        self.assertTrue(entries[1]["bare"])
        self.assertEqual(entries[2]["to"], ["archive.fo"])
        self.assertEqual(entries[2]["types"], ["document"])

    def test_urlskip_compilation_preserves_conservative_redirect_rules(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "||go.redirectingat.com/*^url=http$doc,urlskip=?url\n"
                "||www.google.*/url?sa=*&source=*&cd=&ved=*&url=$urlskip=?url,doc,1p\n"
                "||adslink.pw/*/api?url=http$doc,urlskip=?url\n"
                "||scripts.example.com^$script,urlskip=?url"
            )
            out = c.compile_advanced_urlskips(Path(tmp))
        entries = {(entry["domain"], entry["path"]): entry for entry in out["entries"]}
        self.assertEqual(entries[("go.redirectingat.com", "/")]["required"], ["url"])
        self.assertEqual(entries[("go.redirectingat.com", "/")]["steps"], ["?url"])
        self.assertEqual(entries[("www.google.*", "/url")]["required"], ["cd", "sa", "source", "url", "ved"])
        self.assertEqual(entries[("www.google.*", "/url")]["party"], "first")
        self.assertEqual(entries[("adslink.pw", "/")]["pathSuffix"], "/api")
        self.assertNotIn(("scripts.example.com", "/"), entries)

    def test_uritransform_compilation_preserves_scoped_rules(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "/dp/*/ref=$doc,uritransform=/\\/ref=[^\\/?#]+//,to=www.amazon.*|www.amazon.co.jp\n"
                "/GetPlaybackResources?*%2CCuepointPlaylist$xhr,uritransform=/%2CCuepointPlaylist//,domain=www.primevideo.com"
            )
            out = c.compile_advanced_uritransforms(Path(tmp))
        by_regex = {entry["regex"]: entry for entry in out["entries"]}
        self.assertIn("www.amazon.*", by_regex["\\/ref=[^\\/?#]+"]["to"])
        self.assertEqual(by_regex["%2CCuepointPlaylist"]["types"], ["fetch"])
        self.assertEqual(by_regex["%2CCuepointPlaylist"]["domains"], ["www.primevideo.com"])

    def test_replace_compilation_keeps_fetch_and_script_applicable_rules(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "||www.youtube.com/youtubei/v1/player?$xhr,1p,replace=/\"adPlacements\"/\"no_ads\"/\n"
                "||scripts.example.com/app.js$script,replace=/ads/no_ads/\n"
                "||page.example/$document,replace=/ads/no_ads/"
            )
            out = c.compile_advanced_replaces(Path(tmp))
        self.assertEqual(len(out["entries"]), 2)
        self.assertEqual(out["entries"][0]["replacement"], '"no_ads"')
        self.assertEqual(out["entries"][1]["types"], ["script"])

    def test_method_block_compilation_preserves_party_and_negative_to(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "||tracker.example/collect^$xhr,method=post\n"
                "*$xhr,3p,method=head,redirect-rule=nooptext,to=~example.com\n"
                "@@||tracker.example/collect^$xhr,method=post"
            )
            out = c.compile_advanced_method_blocks(Path(tmp))
        self.assertEqual(len(out["entries"]), 2)
        self.assertEqual(len(out["exceptions"]), 1)
        head = next(entry for entry in out["entries"] if entry["methods"] == ["HEAD"])
        self.assertEqual(head["party"], "third")
        self.assertEqual(head["notTo"], ["example.com"])


    def test_replace_compilation_preserves_commas_inside_regex_values(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "||api.example/items$xhr,replace=/^\\[.+\"aurl\".+/[null,null]/\n"
                "||shop.example/graphql$xhr,replace=/\\{\"id\":\\d{9,11}.+?\\}//g"
            )
            out = c.compile_advanced_replaces(Path(tmp))
        self.assertEqual(len(out["entries"]), 2)
        self.assertEqual(out["entries"][0]["replacement"], "[null,null]")
        self.assertEqual(out["entries"][1]["flags"], "g")

    def test_urlskip_compilation_supports_regex_document_targets(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "/^https?:\\/\\/www\\.[a-z]+\\.com\\/click-\\d+\\b.*[?&]url=http/$doc,to=com,urlskip=?url\n"
            )
            out = c.compile_advanced_urlskips(Path(tmp))
        self.assertEqual(len(out["entries"]), 1)
        self.assertIn("target", out["entries"][0])
        self.assertEqual(out["entries"][0]["to"], ["com"])

    def test_urlskip_preserves_negative_destination_constraints(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "||click.example/out$doc,urlskip=?url,to=~evil.example|example.com\n"
            )
            out = c.compile_advanced_urlskips(Path(tmp))
        self.assertEqual(out["entries"][0]["to"], ["example.com"])
        self.assertEqual(out["entries"][0]["notTo"], ["evil.example"])

    def test_watch_attr_is_an_observation_directive_not_a_filter_condition(self):
        self.assertEqual(
            c.procedural_css_rule(".play:watch-attr(disabled):remove-class(is-locked)"),
            ".play:remove-class(is-locked)",
        )

    def test_matches_media_rules_are_kept_for_runtime_resolution(self):
        self.assertIsNone(c.EXTENDED_CSS_UNSUPPORTED.search(".x:matches-media((min-width: 1px))"))
        self.assertEqual(
            c.procedural_css_rule(".x:matches-media((min-width: 1px)):style(display: none !important;)"),
            ".x:matches-media((min-width: 1px)) { display: none !important; }",
        )


    def test_csp_compilation_keeps_meta_compatible_document_rules(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "$csp=script-src-attr 'none',domain=example.com\n"
                "||ads.example^$csp=script-src 'self'; sandbox allow-same-origin\n"
                "||script.example/app.js$script,csp=script-src\n"
                "@@||ads.example/allowed^$csp=script-src 'self'"
            )
            out = c.compile_advanced_csp_rules(Path(tmp))
        self.assertEqual(len(out["entries"]), 2)
        self.assertEqual(len(out["exceptions"]), 1)
        self.assertEqual(out["entries"][0]["domains"], ["example.com"])
        self.assertNotIn("sandbox", out["entries"][1]["csp"])


    def test_header_block_compilation_preserves_header_regex_commas(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "||scripts.example/app.js$script,header=via:/, 1\\.1 google$/\n"
                "||neg.example/app.js$script,header=x-ad:~*tracker*\n"
                "||pixel.example/$image,header=x-ad\n"
            )
            out = c.compile_advanced_header_blocks(Path(tmp))
        self.assertEqual(len(out["entries"]), 2)
        self.assertEqual(out["entries"][0]["header"], "via")
        self.assertEqual(out["entries"][0]["value"], "/, 1\\.1 google$/")
        self.assertEqual(out["entries"][1]["value"], "*tracker*")
        self.assertTrue(out["entries"][1]["not"])


    def test_permissions_compilation(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "*$domain=example.com,permissions=geolocation=()\n"
                "/.*/$permissions=identity-credentials-get=(),document,strict1p\n"
                "@@||login.example^$permissions=identity-credentials-get\n"
            )
            out = c.compile_advanced_permissions(Path(tmp))
        self.assertEqual(len(out["entries"]), 2)
        self.assertEqual(len(out["exceptions"]), 1)
        self.assertIn("identity-credentials-get", out["entries"][1]["permissions"])
        self.assertEqual(out["entries"][1]["party"], "strict-first")


    def test_navigation_block_compilation(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "/scam\\.php/$document,to=com|xyz\n"
                "||tracker.example/frame.html$frame,3p,to=example.com\n"
                "||notnav.example/$script,to=com\n"
                "@@||allowed.example/$document\n"
            )
            out = c.compile_advanced_navigation_blocks(Path(tmp))
        self.assertEqual(len(out["entries"]), 2)
        self.assertEqual(out["entries"][0]["types"], ["document"])
        self.assertEqual(out["entries"][1]["types"], ["subdocument"])
        self.assertEqual(out["entries"][1]["party"], "third")
        self.assertEqual(len(out["exceptions"]), 1)

    def test_navigation_match_case_is_part_of_deduplication(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "/scam\\.php/$document,to=com\n"
                "/scam\\.php/$document,to=com,match-case\n"
            )
            out = c.compile_advanced_navigation_blocks(Path(tmp))
        self.assertEqual(len(out["entries"]), 2)
        self.assertEqual(sorted(entry.get("matchCase", False) for entry in out["entries"]), [False, True])

    def test_removeparam_to_scope_does_not_become_global(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "$removeparam=s,to=twitter.com|x.com\n"
                "$removeparam=asc_campaign,to=amazon.*|amzn.to\n"
                "$removeparam=unsafe,to=~example.com"
            )
            out = c.compile_advanced_removeparams(Path(tmp))
        self.assertNotIn("s", out["global"])
        self.assertNotIn("asc_campaign", out["global"])
        self.assertNotIn("unsafe", out["global"])
        sites = {site["domain"]: site["params"] for site in out["sites"]}
        self.assertEqual(sites["twitter.com"], ["s"])
        self.assertEqual(sites["x.com"], ["s"])
        self.assertEqual(sites["amazon.*"], ["asc_campaign"])

    def test_document_only_method_rules_are_not_applied_to_fetch_hooks(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "||nav.example/$doc,method=post\n"
                "||both.example/$doc,xhr,method=get\n"
            )
            out = c.compile_advanced_method_blocks(Path(tmp))
        self.assertEqual(len(out["entries"]), 1)
        self.assertIn("fetch", out["entries"][0]["types"])

    def test_strict_party_modifiers_are_preserved(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "||exact.example/app.js$script,strict1p,header=x-ad\n"
                "||other.example/app.js$script,strict3p,header=x-ad\n"
                "||proxy.example/app.js$script,1p,strict3p,header=x-ad"
            )
            out = c.compile_advanced_header_blocks(Path(tmp))
        self.assertEqual([entry["party"] for entry in out["entries"]], ["strict-first", "strict-third", "first+strict-third"])

    def test_negated_navigation_types_do_not_create_inverse_exceptions(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "@@||ups.com/WebTracking/$~subdocument,domain=ups.com\n"
                "@@||frame.example/$subdocument"
            )
            out = c.compile_advanced_navigation_blocks(Path(tmp))
        self.assertEqual(len(out["exceptions"]), 1)
        self.assertEqual(out["exceptions"][0]["types"], ["subdocument"])


    def test_negative_type_complement_keeps_popup_resource_coverage(self):
        self.assertIn("popup", c.ALL_TYPES)
        allow, rule = c.network_rule("||example.com^$~image")
        self.assertIn("popup", rule["trigger"]["resource-type"])
        self.assertNotIn("image", rule["trigger"]["resource-type"])

    def test_fetch_and_object_subrequest_type_aliases_compile(self):
        allow, rule = c.network_rule("||example.com/api$fetch")
        self.assertFalse(allow)
        self.assertEqual(rule["trigger"]["resource-type"], ["fetch"])
        allow, rule = c.network_rule("||example.com/embed$object_subrequest")
        self.assertEqual(rule["trigger"]["resource-type"], ["other"])

    def test_mixed_cosmetic_exception_restores_negative_exception_scope(self):
        rules = c.Rules()
        c.add_cosmetic(rules, "", "##", ".ad")
        c.add_cosmetic(rules, "~bad.example.com,example.com", "#@#", ".ad")
        out = []
        c.append_cosmetic_groups(out, rules, rules.generic_hide)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["trigger"].get("unless-domain"), ["*example.com"])
        self.assertIn("bad\\.example\\.com", out[1]["trigger"]["url-filter"])

    def test_regex_network_block_compilation(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "/\\/trk[0-9]{2}\\.js$/$script,3p,match-case\n"
                "@@/\\/trk99\\.js$/$script\n"
                "/^https:\\/\\/scam\\/[a-z]{10}$/$document\n"
                "/typeless[0-9]{2,4}/\n"
                "||plain.example/$script\n"
            )
            out = c.compile_advanced_network_blocks(Path(tmp), include_builtin=False)
        self.assertEqual(len(out["entries"]), 3)
        self.assertEqual(len(out["exceptions"]), 1)
        self.assertEqual(out["entries"][0]["types"], ["script"])
        self.assertEqual(out["entries"][0]["party"], "third")
        self.assertTrue(out["entries"][0]["matchCase"])
        self.assertEqual(out["entries"][1]["types"], ["document"])
        self.assertIn("document", out["entries"][2]["types"])
        self.assertIn("popup", out["entries"][2]["types"])
        self.assertIn("subdocument", out["entries"][2]["types"])
        self.assertIn("fetch", out["entries"][2]["types"])
        self.assertIn("image", out["entries"][2]["types"])
        self.assertIn("media", out["entries"][2]["types"])
        self.assertEqual(out["entries"][1]["token"], "https://scam/")
        self.assertEqual(out["entries"][2]["token"], "typeless")
        self.assertEqual(c.required_literal_token("example.com/foo"), "example")

    def test_network_block_preserves_top_scope(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "/rotator[0-9]+\\.js/$script,top=example.com|vidara.*\n"
            )
            out = c.compile_advanced_network_blocks(Path(tmp), include_builtin=False)
        self.assertEqual(len(out["entries"]), 1)
        self.assertEqual(out["entries"][0]["top"], ["example.com", "vidara.*"])

    def test_network_block_accepts_noop_redirect_as_safe_block_approximation(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "/rotator[0-9]{2}\\.js/$script,redirect=noop.js\n"
                "/payload[0-9]{2}\\.js/$script,redirect=click2load.html\n"
            )
            out = c.compile_advanced_network_blocks(Path(tmp), include_builtin=False)
        self.assertEqual(len(out["entries"]), 1)
        self.assertIn("rotator", out["entries"][0]["target"])

    def test_simple_surrogate_redirect_is_exported_with_exact_exception(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "||popads.net/pop.js$script,redirect=popads.net.js\n"
                "@@||popads.net/pop.js$script,domain=allowed.example\n"
            )
            out = c.compile_advanced_network_blocks(Path(tmp), include_builtin=False)
        self.assertEqual(len(out["entries"]), 1)
        self.assertEqual(out["entries"][0]["replacement"], "popads.net.js")
        self.assertEqual(out["entries"][0]["types"], ["script"])
        self.assertEqual(len(out["exceptions"]), 1)
        self.assertEqual(out["exceptions"][0]["domains"], ["allowed.example"])

    def test_redirect_rule_is_marked_conditional_in_advanced_network_entries(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "*$script,redirect-rule=noopjs:-1,domain=video.example\n"
                "||cdn.example/ad.js$script,redirect=noopjs:10,domain=video.example\n"
            )
            out = c.compile_advanced_network_blocks(Path(tmp), include_builtin=False)
        conditional = next(entry for entry in out["entries"] if entry["target"] == ".*")
        direct = next(entry for entry in out["entries"] if "cdn" in entry["target"])
        self.assertTrue(conditional["conditional"])
        self.assertFalse(direct.get("conditional", False))
        self.assertEqual(conditional["redirectPriority"], -1)
        self.assertEqual(direct["redirectPriority"], 10)

    def test_network_block_popup_uses_popup_navigation_type(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "/popad[0-9]{2}\\.js/$popup,domain=site.example\n"
                "/underad[0-9]{2}\\.js/$popunder,domain=site.example\n"
            )
            out = c.compile_advanced_network_blocks(Path(tmp), include_builtin=False)
        self.assertEqual(len(out["entries"]), 2)
        self.assertEqual(out["entries"][0]["types"], ["popup"])
        self.assertEqual(out["entries"][1]["types"], ["popup"])

    def test_simple_popup_rules_are_exported_for_decoyed_window_open_blocking(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "||popads.example^$popup\n"
                "||scopedpop.example^$popup,domain=video.example\n"
                "@@||popads.example^$popup\n"
                "@@||popads.example^$popup,domain=allowed.example\n"
                "||video.example/openad.js$script,popup\n"
            )
            out = c.compile_advanced_network_blocks(Path(tmp), include_builtin=False)
        self.assertEqual(len(out["entries"]), 2)
        self.assertEqual(out["entries"][0]["types"], ["popup"])
        self.assertEqual(out["entries"][0]["domains"], ["video.example"])
        self.assertEqual(out["entries"][1]["types"], ["popup", "script"])
        self.assertEqual(out["popupHosts"], ["popads.example"])
        self.assertEqual(out["popupExceptionHosts"], ["popads.example"])
        self.assertEqual(len(out["exceptions"]), 1)
        self.assertEqual(out["exceptions"][0]["types"], ["popup"])
        self.assertEqual(out["exceptions"][0]["domains"], ["allowed.example"])

    def test_popup_infrastructure_hosts_are_compact_and_unscoped(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "||popupad.example^\n"
                "||popupad.example^$popup\n"
                "||scoped.example^$domain=video.example\n"
                "||scoped.example^$popup\n"
                "||popup-only.example^$popup\n"
            )
            out = c.compile_advanced_network_blocks(Path(tmp), include_builtin=False)
        self.assertEqual(out["popupInfrastructureHosts"], ["popupad.example"])

    def test_simple_noop_media_redirect_is_exported_for_neutral_media_recovery(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "||media.example/prerolls$media,redirect=noopmp4-1s,domain=video.example\n"
                "@@||media.example/prerolls/ok$media,redirect=noopmp4-1s,domain=video.example\n"
            )
            out = c.compile_advanced_network_blocks(Path(tmp), include_builtin=False)
        self.assertEqual(len(out["entries"]), 1)
        self.assertEqual(out["entries"][0]["types"], ["media"])
        self.assertEqual(out["entries"][0]["replacement"], "noopmp4-1s")
        self.assertEqual(out["entries"][0]["domains"], ["video.example"])
        self.assertEqual(len(out["exceptions"]), 1)

    def test_network_block_exports_stylesheet_and_object_kinds(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "/rotator[0-9]{2}\\.css/$css,3p,match-case\n"
                "/object-ad[0-9]{2}/$object\n"
            )
            out = c.compile_advanced_network_blocks(Path(tmp), include_builtin=False)
        self.assertEqual(out["entries"][0]["types"], ["style"])
        self.assertEqual(out["entries"][1]["types"], ["object"])

    def test_typeless_network_block_includes_element_resource_kinds(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text("/typeless-ad[0-9]{2}/\n")
            out = c.compile_advanced_network_blocks(Path(tmp), include_builtin=False)
        self.assertIn("style", out["entries"][0]["types"])
        self.assertIn("object", out["entries"][0]["types"])

    def test_network_block_exports_exact_simple_redirect_exceptions(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "||ads.example/ad.js$script,redirect=noopjs\n"
                "@@||ads.example/ad.js$script,domain=allowed.example\n"
                "@@||ads.example/ad.js$script,domain=second.example\n"
                "@@||unrelated.example/x.js$script,domain=allowed.example\n"
            )
            out = c.compile_advanced_network_blocks(Path(tmp), include_builtin=False)
        self.assertEqual(len(out["entries"]), 1)
        self.assertEqual(len(out["exceptions"]), 1)
        self.assertIn("ads", out["exceptions"][0]["target"])
        self.assertEqual(out["exceptions"][0]["domains"], ["allowed.example", "second.example"])

    def test_network_block_preserves_simple_denyallow_targets(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "/rotating[0-9]{2}\\.js/$script,denyallow=cdn.example|net,domain=site.example\n"
            )
            out = c.compile_advanced_network_blocks(Path(tmp), include_builtin=False)
        self.assertEqual(len(out["entries"]), 1)
        self.assertEqual(out["entries"][0]["denyallow"], ["cdn.example", "net"])
        self.assertEqual(c.required_literal_token("foo|bar"), "")

    def test_badfilter_removes_advanced_method_rules(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "list.txt").write_text(
                "||tracker.example/collect^$xhr,method=post\n"
                "||tracker.example/collect^$xhr,method=post,badfilter"
            )
            out = c.compile_advanced_method_blocks(Path(tmp))
        self.assertEqual(out["entries"], [])

    def test_host_rules_match_nested_subdomains(self):
        regex = c.pattern_to_regex("||example.com^")
        self.assertTrue(re.search(regex, "https://a.b.example.com/"))
        self.assertTrue(re.search(regex, "https://example.com/"))
        self.assertFalse(re.search(regex, "https://notexample.com/"))
        condition = c.domain_url_condition("example.com")
        self.assertTrue(re.search(condition, "https://a.b.example.com/"))


class Navigation(unittest.TestCase):
    def test_network_only_blocker_never_blocks_opening_a_page(self):
        rules = c.Rules()
        c.parse_list("||ads.com^\n@@||ads.com/ok", rules, True, False)
        out = c.emit(rules, allow_navigation=True)
        self.assertEqual(out[-2], c.ALLOW_NAVIGATION)
        self.assertEqual(out[-1]["trigger"]["url-filter"], r"^[^:]+://+([^:/]+\.)*ads\.com/ok")
        self.assertEqual(len(out), 3)


    def test_document_popup_navigation_block_survives_navigation_safety(self):
        rules = c.Rules()
        c.parse_list("||popupdoc.example^$document,popup\n@@||popupdoc.example/ok", rules, True, False)
        out = c.emit(rules, allow_navigation=True)
        nav = out.index(c.ALLOW_NAVIGATION)
        block = next(i for i, r in enumerate(out) if "popupdoc\.example" in r["trigger"]["url-filter"] and r["action"]["type"] == "block")
        self.assertGreater(block, nav)

    def test_explicit_navigation_blocks_survive_navigation_safety(self):
        rules = c.Rules()
        c.parse_list("||ads.example^\n||popup.example^$document\n@@||popup.example/ok", rules, True, False)
        out = c.emit(rules, allow_navigation=True)
        nav = out.index(c.ALLOW_NAVIGATION)
        popup = next(i for i, r in enumerate(out) if "popup\.example" in r["trigger"]["url-filter"] and r["action"]["type"] == "block")
        exception = next(i for i, r in enumerate(out) if "popup\.example/ok" in r["trigger"]["url-filter"])
        self.assertLess(nav, popup)
        self.assertLess(popup, exception)

    def test_off_by_default_so_selectors_keep_working(self):
        out, _ = compile_lines("||ads.com^", "##.ad")
        self.assertNotIn(c.ALLOW_NAVIGATION, out)

    def test_exceptions_only_keeps_exceptions_but_not_blocks(self):
        rules = c.Rules()
        c.parse_list("||ads.com^\n@@||ads.com/ok", rules, True, False, exceptions_only=True)
        out = c.emit(rules)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["action"]["type"], "ignore-previous-rules")

    def test_rule_budget_preserves_exceptions(self):
        rules = c.Rules()
        c.parse_list("||one.example^\n||two.example^\n||three.example^\n@@||one.example/ok", rules, True, False)
        out, removed = c.enforce_rule_budget(c.emit(rules), 2)
        self.assertEqual(removed, 2)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[-1]["action"]["type"], "ignore-previous-rules")


    def test_supported_scriptlets_include_minified_map_entries(self):
        names = c.supported_scriptlet_names()
        self.assertGreater(len(names), 400)
        self.assertIn("abort-current-inline-script", names)
        self.assertIn("ubo-acs", names)


    def test_preindexed_domain_payload_indexes_and_strips_positive_domains(self):
        payload = c.preindexed_domain_payload([
            {"domains": ["example.com", "google.*"], "rules": [{"css": "a"}], "excluded": []},
            {"domains": ["*"], "rules": [{"css": "b"}]},
        ])
        self.assertEqual(payload["x"], ["example.com"])
        self.assertEqual(payload["xi"], [[0]])
        self.assertEqual(payload["y"], ["google"])
        self.assertEqual(payload["yi"], [[0]])
        self.assertEqual(payload["w"], [["*", 1]])
        self.assertNotIn("domains", payload["e"][0])
        self.assertEqual(payload["e"][1]["domains"], ["*"])

    def test_preindexed_domain_payload_keeps_negated_domain_semantics(self):
        payload = c.preindexed_domain_payload([
            {"domains": ["example.com", "~sub.example.com"], "rules": [{"css": "a"}]},
            {"domains": ["~example.com"], "rules": [{"css": "b"}]},
        ])
        self.assertEqual(payload["x"], ["example.com"])
        self.assertEqual(payload["xi"], [[0]])
        self.assertEqual(payload["w"], [["*", 1]])
        self.assertEqual(payload["e"][0]["domains"], ["example.com", "~sub.example.com"])
        self.assertEqual(payload["e"][1]["domains"], ["~example.com"])

    def test_early_scriptlet_payload_is_preindexed_and_deduplicated(self):
        payload = c.early_scriptlet_payload([
            {"domains": ["example.com", "google.*", "*"], "scriptlets": [{"name": "set-constant", "args": ["a", "1"]}]},
            {"domains": ["example.com"], "scriptlets": [{"name": "set-constant", "args": ["a", "1"]}]},
        ])
        self.assertEqual(payload["x"], ["example.com"])
        self.assertEqual(payload["xi"], [[0, 1]])
        self.assertEqual(payload["y"], ["google"])
        self.assertEqual(payload["yi"], [[0]])
        self.assertEqual(payload["w"], [["*", 0]])
        self.assertEqual(payload["n"], ["set-constant"])
        self.assertEqual(payload["s"], [[0, ["a", "1"]]])
        self.assertEqual(payload["e"][0]["s"], [0])


if __name__ == "__main__":
    unittest.main()
