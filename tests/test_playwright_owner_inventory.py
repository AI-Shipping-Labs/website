"""Policy tests for the final pytest-collected Playwright owner baseline."""

from __future__ import annotations

import hashlib
import shutil
import tempfile
import textwrap
from pathlib import Path
from unittest import defaultTestLoader

from django.test import SimpleTestCase

from scripts.playwright_owner_inventory import (
    InventoryError,
    collect_inventory,
    collect_owner_ids,
    load_live_manifest,
    validate_inventory,
)
from scripts.playwright_owner_inventory_ceilings import (
    LEGACY_DECLARED_BROWSER_CEILING,
    LEGACY_NON_BROWSER_CEILING,
)

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = ROOT / ".tmp" / "playwright-owner-policy-tests"

WORKTREE_SESSION_GUARD_OWNER_IDS = frozenset(
    f"playwright_tests/test_worktree_session_guard.py::{name}"
    for name in (
        "test_ambient_serial_run_gets_the_unsuffixed_name",
        "test_blank_worker_env_is_treated_as_controller",
        "test_config_cache_poison_does_not_survive_into_the_next_test",
        "test_conflict_message_sanitizes_recorded_holder_command",
        "test_controller_process_has_no_worker_id",
        "test_db_settings_hook_applies_the_worker_suffix",
        "test_db_settings_hook_leaves_non_sqlite_engines_alone",
        "test_db_settings_hook_overrides_an_earlier_test_name",
        "test_dead_holder_metadata_does_not_block_future_session",
        "test_each_worker_gets_a_distinct_database_file",
        "test_invalid_pinned_port_does_not_block_parallelism",
        "test_next_test_sees_a_clean_config_cache",
        "test_non_local_playwright_base_url_does_not_claim_guard",
        "test_parallelism_is_allowed_without_a_pinned_port",
        "test_pinned_port_is_allowed_without_parallelism",
        "test_pinned_port_with_parallelism_fails_fast",
        "test_release_allows_retry_in_same_worktree",
        "test_remote_base_url_ignores_the_pinned_port_check",
        "test_requested_worker_count_is_read_from_the_n_option",
        "test_same_worktree_conflict_fails_fast_with_holder_details",
        "test_second_separate_invocation_is_still_blocked",
        "test_separate_worktree_roots_are_allowed_concurrently",
        "test_serial_run_keeps_the_historical_database_name",
        "test_sessionfinish_releases_and_clears_guard",
        "test_sessionstart_claims_guard_for_local_direct_pytest",
        "test_worker_database_name_defaults_to_the_ambient_worker",
        "test_worker_database_name_still_passes_the_unsafe_database_guard",
        "test_worker_databases_stay_inside_their_own_worktree",
        "test_worker_id_is_sanitized_for_filesystem_use",
        "test_worker_process_does_not_re_run_the_pinned_port_check",
        "test_worker_process_reports_its_id",
        "test_xdist_controller_still_claims_the_worktree_guard",
        "test_xdist_worker_does_not_claim_the_worktree_guard",
    )
)

REPOSITORY_STATIC_OWNER_IDS = frozenset({
    "playwright_tests/test_member_api_keys_1111.py::"
    "TestMemberAPIKeysAccountUI::test_skill_directory_exists_in_repo",
    "playwright_tests/test_tailwind_build_1383.py::"
    "test_compiled_bundle_contains_dynamic_product_selectors",
    "playwright_tests/test_workshop_video_no_autoplay_899.py::"
    "test_fixture_range_response_matrix",
})

REPOSITORY_STATIC_DESTINATIONS = (
    "tests.test_member_api_skill_repository.MemberApiSkillRepositoryTest."
    "test_member_api_skill_directory_contains_required_docs",
    "tests.test_tailwind_build.TailwindSourceContractTest."
    "test_compiled_bundle_contains_every_dynamic_product_selector",
    "tests.test_video_fixture_range_response.VideoFixtureRangeResponseTest."
    "test_full_and_single_range_response_matrix",
)

DEV_GOTO_RESILIENCE_GUARD_OWNER_IDS = frozenset({
    "playwright_tests/test_dev_goto_resilience_guard.py::"
    "test_dev_eligible_files_route_navigation_through_goto_with_retry",
    "playwright_tests/test_dev_goto_resilience_guard.py::"
    "test_dev_eligible_universe_is_discoverable",
})

DEV_GOTO_RESILIENCE_GUARD_DESTINATION = (
    "tests.test_dev_goto_resilience_guard.DevGotoResilienceGuardTest"
)

DATE_ROT_GUARD_OWNER_IDS = frozenset({
    "playwright_tests/test_date_rot_guard.py::"
    "test_date_rot_guard_allows_reasoned_fixed_dates_and_frozen_exact_copy",
    "playwright_tests/test_date_rot_guard.py::"
    "test_date_rot_guard_rejects_chained_label_fill_for_start_date",
    "playwright_tests/test_date_rot_guard.py::"
    "test_date_rot_guard_rejects_chained_locator_fill_for_start_date",
    "playwright_tests/test_date_rot_guard.py::"
    "test_date_rot_guard_rejects_iso_timestamp_with_t_boundary",
    "playwright_tests/test_date_rot_guard.py::"
    "test_date_rot_guard_rejects_unsafe_future_sensitive_fixture",
    "playwright_tests/test_date_rot_guard.py::"
    "test_date_rot_guard_rejects_unsafe_sprint_start_date_fixture",
    "playwright_tests/test_date_rot_guard.py::"
    "test_no_unsafe_hard_coded_2026_dates_in_future_sensitive_playwright_fixtures",
})

DATE_ROT_GUARD_DESTINATION = "tests.test_date_rot_guard.DateRotGuardTest"

PORT_RESOLUTION_POLICY_OWNER_IDS = frozenset({
    "playwright_tests/test_conftest_port_resolution.py::"
    "test_invalid_or_nonpositive_falls_back_to_free_port",
    "playwright_tests/test_conftest_port_resolution.py::"
    "test_resolved_port_is_memoized",
    "playwright_tests/test_conftest_port_resolution.py::"
    "test_unset_falls_back_to_free_port",
    "playwright_tests/test_conftest_port_resolution.py::"
    "test_valid_positive_port_is_honored_verbatim",
    "playwright_tests/test_conftest_port_resolution.py::"
    "test_zero_falls_back_to_free_port",
})

PORT_RESOLUTION_POLICY_DESTINATION = (
    "tests.test_conftest_port_resolution.ConftestPortResolutionTest"
)


class SyntheticCollectionTestCase(SimpleTestCase):
    def setUp(self):
        super().setUp()
        SCRATCH.mkdir(parents=True, exist_ok=True)
        self.root = Path(tempfile.mkdtemp(prefix="case-", dir=SCRATCH))
        (self.root / ".tmp").mkdir()
        (self.root / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
        (self.root / "playwright_tests").mkdir()
        (self.root / "playwright_tests" / "__init__.py").write_text("", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.root)
        super().tearDown()

    def write(self, relative_path: str, source: str) -> None:
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(source), encoding="utf-8")

    def collect(self):
        return collect_owner_ids(root=self.root)

    def collect_details(self):
        return collect_inventory(root=self.root)


class FinalPytestCollectionTests(SyntheticCollectionTestCase):
    def test_only_explicit_final_callables_are_reported_as_declared(self):
        self.write(
            "playwright_tests/test_declarations.py",
            """
            import functools
            import pytest

            from scripts.browser_journey_policy import browser_journey


            pytestmark = pytest.mark.core


            def wrapping(decorated):
                @functools.wraps(decorated)
                def wrapper():
                    return decorated()
                return wrapper


            @wrapping
            @browser_journey
            def test_wrapped_after_declaration():
                return None


            @browser_journey
            @wrapping
            def test_final_wrapper_declared():
                return None


            @browser_journey
            def test_replaced_through_globals():
                return None


            def replacement():
                return None


            globals()["test_replaced_through_globals"] = replacement


            class TestOrdinaryInheritedMark:
                pytestmark = pytest.mark.core

                def test_mark_is_not_declaration(self):
                    return None


            def generated_callable():
                return None
            """,
        )
        self.write(
            "conftest.py",
            """
            import pytest

            from scripts.browser_journey_policy import browser_journey


            def pytest_pycollect_makeitem(collector, name, obj):
                if name == "generated_callable":
                    return pytest.Function.from_parent(
                        collector,
                        name="test_plugin_generated",
                        callobj=browser_journey(obj),
                    )
                return None
            """,
        )

        inventory = self.collect_details()

        self.assertEqual(
            inventory.declared_owners,
            {
                "playwright_tests/test_declarations.py::test_final_wrapper_declared",
                "playwright_tests/test_declarations.py::test_plugin_generated",
            },
        )
        self.assertNotIn(
            "playwright_tests/test_declarations.py::test_replaced_through_globals",
            inventory.declared_owners,
        )
        self.assertNotIn(
            "playwright_tests/test_declarations.py::TestOrdinaryInheritedMark::test_mark_is_not_declaration",
            inventory.declared_owners,
        )

    def test_runtime_replacement_and_collection_hook_use_final_items(self):
        self.write(
            "playwright_tests/test_runtime.py",
            """
            def test_replaced_definition():
                raise AssertionError("the replaced source callable must not matter")


            def final_callable():
                return None


            globals()["test_replaced_definition"] = final_callable


            def test_removed_by_hook():
                return None


            def test_kept_by_hook():
                return None
            """,
        )
        self.write(
            "conftest.py",
            """
            def pytest_collection_modifyitems(items):
                items[:] = [item for item in items if item.name != "test_removed_by_hook"]
            """,
        )

        owners, item_count = self.collect()

        self.assertEqual(item_count, 2)
        self.assertEqual(
            owners,
            [
                "playwright_tests/test_runtime.py::test_kept_by_hook",
                "playwright_tests/test_runtime.py::test_replaced_definition",
            ],
        )

    def test_plugin_generation_and_all_parametrization_scopes_normalize(self):
        self.write(
            "playwright_tests/test_dynamic.py",
            """
            import pytest


            pytestmark = pytest.mark.parametrize("module_case", ["m1", "m2"])


            @pytest.mark.parametrize("class_case", ["c1", "c2"])
            class TestMatrix:
                @pytest.mark.parametrize("function_case", ["f1", "f2"])
                def test_scoped_params(self, module_case, class_case, function_case):
                    return None


            def generated_callable():
                return None
            """,
        )
        self.write(
            "conftest.py",
            """
            import pytest


            def pytest_pycollect_makeitem(collector, name, obj):
                if name == "generated_callable":
                    return pytest.Function.from_parent(
                        collector,
                        name="test_plugin_generated",
                        callobj=obj,
                    )
                return None
            """,
        )

        owners, item_count = self.collect()

        self.assertEqual(item_count, 9)
        self.assertEqual(
            owners,
            [
                "playwright_tests/test_dynamic.py::TestMatrix::test_scoped_params",
                "playwright_tests/test_dynamic.py::test_plugin_generated",
            ],
        )

    def test_collect_only_never_sets_up_browser_server_database_or_autouse_fixtures(self):
        self.write(
            "playwright_tests/conftest.py",
            """
            import pytest


            @pytest.fixture(scope="session")
            def browser():
                raise AssertionError("browser fixture started during collection")


            @pytest.fixture(scope="session")
            def django_server():
                raise AssertionError("server fixture started during collection")


            @pytest.fixture(scope="session")
            def django_db_setup():
                raise AssertionError("database fixture started during collection")


            @pytest.fixture(autouse=True)
            def autouse_probe():
                raise AssertionError("autouse fixture started during collection")
            """,
        )
        self.write(
            "playwright_tests/test_browserless_collection.py",
            """
            def test_owner(browser, django_server, django_db_setup):
                return None
            """,
        )

        owners, item_count = self.collect()

        self.assertEqual(item_count, 1)
        self.assertEqual(
            owners,
            ["playwright_tests/test_browserless_collection.py::test_owner"],
        )

    def test_duplicate_final_owner_identity_is_rejected(self):
        self.write(
            "playwright_tests/test_duplicate.py",
            """
            def test_owner():
                return None
            """,
        )
        self.write(
            "conftest.py",
            """
            import pytest


            def another_callable():
                return None


            def pytest_collection_modifyitems(items):
                original = items[0]
                duplicate = pytest.Function.from_parent(
                    original.parent,
                    name=original.name,
                    callobj=another_callable,
                )
                items.append(duplicate)
            """,
        )

        with self.assertRaisesRegex(InventoryError, "duplicate owner identity.*test_owner"):
            self.collect()

    def test_unsupported_custom_item_is_rejected_with_exact_id(self):
        self.write(
            "playwright_tests/test_custom.py",
            """
            custom_owner = object()
            """,
        )
        self.write(
            "conftest.py",
            """
            import pytest


            class CustomOwner(pytest.Item):
                def runtest(self):
                    return None


            def pytest_pycollect_makeitem(collector, name, obj):
                if name == "custom_owner":
                    return CustomOwner.from_parent(collector, name="test_custom_owner")
                return None
            """,
        )

        with self.assertRaisesRegex(
            InventoryError,
            "unsupported collected item `playwright_tests/test_custom.py::test_custom_owner`",
        ):
            self.collect()

    def test_source_collection_drift_reports_uncollected_module(self):
        self.write("playwright_tests/test_empty.py", "VALUE = 1\n")
        self.write(
            "playwright_tests/test_owner.py",
            """
            def test_owner():
                return None
            """,
        )

        with self.assertRaisesRegex(
            InventoryError,
            "source/collection drift: uncollected modules: playwright_tests/test_empty.py",
        ):
            self.collect()

    def test_owner_order_is_independent_of_argument_and_hook_order(self):
        self.write(
            "playwright_tests/test_zed.py",
            """
            def test_zed():
                return None
            """,
        )
        self.write(
            "playwright_tests/test_alpha.py",
            """
            def test_alpha():
                return None
            """,
        )
        self.write(
            "conftest.py",
            """
            def pytest_collection_modifyitems(items):
                items.reverse()
            """,
        )

        owners, _ = self.collect()

        self.assertEqual(
            owners,
            [
                "playwright_tests/test_alpha.py::test_alpha",
                "playwright_tests/test_zed.py::test_zed",
            ],
        )


class InventoryRatchetTests(SimpleTestCase):
    declared = "playwright_tests/test_browser.py::TestJourney::test_owner"
    non_browser = "playwright_tests/test_api.py::test_owner"

    def manifest(self, *, declared=None, non_browser=None):
        declared = [self.declared] if declared is None else declared
        non_browser = (
            {
                self.non_browser: {
                    "category": "api",
                    "reason": "Uses an HTTP client without a browser journey.",
                    "relocation": "events/tests/",
                }
            }
            if non_browser is None
            else non_browser
        )
        return {
            "schema_version": 1,
            "LEGACY_DECLARED_BROWSER": declared,
            "LEGACY_NON_BROWSER": non_browser,
        }

    @staticmethod
    def digest(owners):
        return hashlib.sha256("\n".join(sorted(owners)).encode()).hexdigest()

    def validate(
        self,
        collected,
        manifest=None,
        declared_ceiling=None,
        non_browser_ceiling=None,
        declared_owners=None,
        expected_declared_ceiling=None,
        expected_non_browser_ceiling=None,
    ):
        declared_ceiling = declared_ceiling or {self.declared}
        non_browser_ceiling = non_browser_ceiling or {self.non_browser}
        expected_declared_ceiling = expected_declared_ceiling or {self.declared}
        expected_non_browser_ceiling = expected_non_browser_ceiling or {self.non_browser}
        return validate_inventory(
            set(collected),
            manifest or self.manifest(),
            declared_ceiling=declared_ceiling,
            non_browser_ceiling=non_browser_ceiling,
            expected_ceiling_counts={
                "LEGACY_DECLARED_BROWSER": 1,
                "LEGACY_NON_BROWSER": 1,
            },
            expected_ceiling_digests={
                "LEGACY_DECLARED_BROWSER": self.digest(expected_declared_ceiling),
                "LEGACY_NON_BROWSER": self.digest(expected_non_browser_ceiling),
            },
            declared_owners=set(declared_owners or ()),
        )

    def test_exact_partition_passes(self):
        self.assertEqual(self.validate({self.declared, self.non_browser}), [])

    def test_new_node_inside_listed_file_is_not_covered_by_file(self):
        new_owner = "playwright_tests/test_browser.py::TestJourney::test_new_owner"
        errors = self.validate({self.declared, self.non_browser, new_owner})
        self.assertIn(f"new owner: `{new_owner}`", "\n".join(errors))
        self.assertIn("@browser_journey", "\n".join(errors))

    def test_declared_new_owner_grows_without_live_or_ceiling_edit(self):
        new_owner = "playwright_tests/test_browser.py::test_explicit_new_owner"
        self.assertEqual(
            self.validate(
                {self.declared, self.non_browser, new_owner},
                declared_owners={new_owner},
            ),
            [],
        )

    def test_migrated_owner_shrinks_live_only_and_keeps_immutable_ceiling(self):
        manifest = self.manifest(declared=[])
        self.assertEqual(
            self.validate(
                {self.declared, self.non_browser},
                manifest=manifest,
                declared_owners={self.declared},
            ),
            [],
        )

    def test_declared_owner_cannot_remain_in_live_manifest(self):
        joined = "\n".join(
            self.validate(
                {self.declared, self.non_browser},
                declared_owners={self.declared},
            )
        )
        self.assertIn(f"declared live owner: `{self.declared}`", joined)
        self.assertIn("Remove only its live entry", joined)

    def test_stale_and_replacement_ids_both_report_exact_next_actions(self):
        replacement = "playwright_tests/test_browser.py::TestJourney::test_replacement"
        errors = self.validate({replacement, self.non_browser})
        joined = "\n".join(errors)
        self.assertIn(f"new owner: `{replacement}`", joined)
        self.assertIn(f"stale live owner: `{self.declared}`", joined)
        self.assertIn("leave the immutable ceiling unchanged", joined)

    def test_retiring_live_id_shrinks_live_only_and_keeps_ceiling(self):
        manifest = self.manifest(declared=[])
        errors = self.validate(
            {self.non_browser},
            manifest=manifest,
            declared_ceiling={self.declared},
        )
        self.assertEqual(errors, [])

    def test_overlap_and_missing_review_fields_fail_exact_owner(self):
        manifest = self.manifest(
            declared=[self.declared, self.non_browser],
            non_browser={self.non_browser: {"category": "", "reason": "", "relocation": ""}},
        )
        joined = "\n".join(self.validate({self.declared, self.non_browser}, manifest=manifest))
        self.assertIn(f"overlap: `{self.non_browser}`", joined)
        self.assertIn(f"missing category: `{self.non_browser}`", joined)
        self.assertIn(f"missing reason: `{self.non_browser}`", joined)
        self.assertIn(f"missing relocation: `{self.non_browser}`", joined)

    def test_ceiling_growth_fails_with_exact_id_and_revert_action(self):
        growth = "playwright_tests/test_browser.py::test_illegal_ceiling_growth"
        joined = "\n".join(
            self.validate(
                {self.declared, self.non_browser},
                declared_ceiling={self.declared, growth},
            )
        )
        self.assertIn("ceiling growth: LEGACY_DECLARED_BROWSER", joined)
        self.assertIn(f"`{growth}`", joined)
        self.assertIn("Revert the ceiling change", joined)

    def test_same_size_ceiling_replacement_cannot_reuse_retired_debt(self):
        replacement = "playwright_tests/test_browser.py::test_replacement_debt"
        joined = "\n".join(
            self.validate(
                {self.non_browser, replacement},
                manifest=self.manifest(declared=[]),
                declared_ceiling={replacement},
                declared_owners={replacement},
                expected_declared_ceiling={self.declared},
            )
        )
        self.assertIn("immutable ceiling changed: LEGACY_DECLARED_BROWSER", joined)
        self.assertIn("remove every replacement", joined)


class CurrentRepositoryInventoryTests(SimpleTestCase):
    recap_api_owner = (
        "playwright_tests/test_event_recap.py::"
        "TestRecapThroughTheStaffApi::test_organiser_publishes_weekly_notes_from_a_script"
    )
    bookclub_api_owner = (
        "playwright_tests/test_book_club_summary_notifications_1374.py::"
        "TestAdminApi::test_admin_publish_observable_and_idempotent"
    )
    community_api_owners = frozenset({
        "playwright_tests/test_call_profiles_1404.py::"
        "TestCallProfileApiJourney::test_api_delete_protects_history_then_allows_hiding",
        "playwright_tests/test_sprint_progress_evidence_api.py::"
        "test_staff_operator_classifies_next_sprint_candidates",
        "playwright_tests/test_sprint_roster_activity_1202.py::"
        "test_staff_token_reads_roster_activity_api",
    })
    slack_live_owner = (
        "playwright_tests/test_slack_integration.py::test_post_slack_announcement_real"
    )
    content_http_owners = frozenset({
        "playwright_tests/test_legacy_recording_redirects_1381.py::"
        "test_unmapped_legacy_recording_is_a_genuine_404",
        "playwright_tests/test_search_indexing_policy_1379.py::"
        "test_trailing_slash_redirects_apply_noindex_only_to_private_targets",
    })
    event_api_owners = frozenset({
        "playwright_tests/test_event_calendar_lifecycle_1073.py::"
        "TestApiCalendarLifecycle::test_api_patch_cancel_enqueues_calendar_cancel",
        "playwright_tests/test_event_calendar_lifecycle_1073.py::"
        "TestApiCalendarLifecycle::test_api_patch_reschedule_enqueues_calendar_update",
        "playwright_tests/test_event_operator_workflow_1285.py::"
        "test_token_api_publish_is_scoped_and_idempotent",
        "playwright_tests/test_event_zoom_lifecycle_1074.py::"
        "TestApiZoomLifecycle::test_api_patch_cancel_deletes_zoom_meeting_and_clears_fields",
        "playwright_tests/test_event_zoom_lifecycle_1074.py::"
        "TestApiZoomLifecycle::test_api_patch_reschedule_patches_existing_zoom_meeting",
        "playwright_tests/test_event_zoom_lifecycle_1074.py::"
        "TestApiZoomLifecycle::test_api_series_rename_patches_auto_titled_zoom_occurrences",
    })
    event_calendar_http_owners = frozenset({
        "playwright_tests/test_event_detail_registration.py::"
        "TestPostRegistrationConfirmation::test_ics_download_returns_vcalendar",
        "playwright_tests/test_events_calendar_feed.py::"
        "TestAnonymousHttpFetchOfFeed::test_feed_returns_200_and_includes_public_events",
        "playwright_tests/test_events_calendar_feed.py::"
        "TestEditsPropagateAsUpdatesNotDuplicates::"
        "test_edited_event_appears_once_with_higher_sequence",
        "playwright_tests/test_events_calendar_feed.py::"
        "TestEtagShortCircuit::test_if_none_match_returns_304_then_200_after_edit",
        "playwright_tests/test_events_calendar_feed.py::"
        "TestExternalEventsAreMarkedInFeed::test_maven_event_summary_location_url",
        "playwright_tests/test_events_calendar_feed.py::"
        "TestGatedAndDraftStayOutOfPublicFeed::test_only_open_published_event_appears",
        "playwright_tests/test_events_calendar_feed.py::"
        "TestPerEventDownloadDropsMembersOnlyPrefix::"
        "test_gated_event_download_has_no_members_only_prefix",
        "playwright_tests/test_events_calendar_feed.py::"
        "TestPerEventDownloadDropsMembersOnlyPrefix::"
        "test_gated_external_download_keeps_hosted_drops_members_only",
        "playwright_tests/test_events_calendar_feed.py::"
        "TestPerEventDownloadDropsMembersOnlyPrefix::test_open_event_download_is_plain_title",
    })
    studio_auth_http_owners = frozenset({
        "playwright_tests/test_custom_banner_upload_931.py::"
        "TestCustomBannerPanel::test_non_staff_cannot_upload",
        "playwright_tests/test_studio_event_duplicates.py::"
        "TestNonStaffBlocked::test_member_gets_403",
        "playwright_tests/test_studio_user_detail_tier_override.py::"
        "TestNonStaffCannotReachEndpoint::test_member_post_is_blocked",
        "playwright_tests/test_studio_user_merge.py::"
        "TestNonStaffBlocked::test_member_gets_403",
    })
    browser_lifecycle_owners = frozenset({
        "playwright_tests/test_browser_lifecycle_1418.py::"
        "test_cleanup_attempts_every_context_and_aggregates_all_errors",
        "playwright_tests/test_browser_lifecycle_1418.py::"
        "test_intentional_failure_probe_still_cleans_before_following_node",
        "playwright_tests/test_browser_lifecycle_1418.py::"
        "test_node_after_direct_contexts_starts_with_zero_resources",
        "playwright_tests/test_browser_lifecycle_1418.py::"
        "test_node_after_page_fixture_starts_with_zero_resources",
        "playwright_tests/test_browser_lifecycle_1418.py::"
        "test_static_node_does_not_require_browser",
    })
    migrated_owner = "playwright_tests/test_dev_smoke_sitemap.py::test_sitemap_xml_is_served"
    tag_cache_isolation_owner = (
        "playwright_tests/test_status_contrast_1279.py::test_visitor_gets_not_found_for_unknown_tag"
    )
    campaign_owner = (
        "playwright_tests/test_studio_campaigns.py::"
        "TestStaffReconcilesAmbiguousDelivery::"
        "test_duplicate_risk_confirmations_gate_retry_and_assume_sent"
    )
    issue_1528_owners = frozenset({
        "playwright_tests/test_member_plan_edit.py::"
        "TestMemberOpensOwnPlan::"
        "test_member_can_complete_checkpoint_but_has_no_delete_control",
        "playwright_tests/test_member_plan_edit.py::"
        "TestMemberOpensOwnPlan::"
        "test_member_deterministic_task_error_reverts_without_retry",
        "playwright_tests/test_studio_plan_editor.py::"
        "TestStaffEditsSummaryInline::"
        "test_deterministic_summary_error_does_not_retry",
        "playwright_tests/test_studio_plan_editor.py::"
        "TestStaffDeleteRetryPolicy::"
        "test_lost_success_then_not_found_does_not_restore_ghost",
        "playwright_tests/test_studio_plan_editor.py::"
        "TestStaffDeleteRetryPolicy::"
        "test_network_failure_retries_once_then_delete_succeeds",
        "playwright_tests/test_studio_plan_editor.py::"
        "TestStaffDeleteRetryPolicy::"
        "test_forbidden_delete_restores_immediately_without_retry",
        "playwright_tests/test_studio_plan_editor.py::"
        "TestStaffDeleteRetryPolicy::"
        "test_deleting_only_checkpoint_reveals_empty_week_hint",
        "playwright_tests/test_studio_plan_editor.py::"
        "TestStaffSeesRevertOnApiFailure::"
        "test_checkpoint_edit_deterministic_error_does_not_retry",
    })
    issue_1529_owners = frozenset({
        "playwright_tests/test_studio_confirm_guard_1529.py::"
        "TestStudioConfirmGuard::"
        "test_apostrophe_course_unenroll_cancel_then_accepts_without_script_injection",
        "playwright_tests/test_studio_confirm_guard_1529.py::"
        "TestStudioConfirmGuard::"
        "test_apostrophe_instructor_remove_cancel_then_accepts",
        "playwright_tests/test_studio_confirm_guard_1529.py::"
        "TestStudioConfirmGuard::"
        "test_revoke_access_keeps_dynamic_email_and_existing_post",
    })
    issue_1530_owners = frozenset({
        "playwright_tests/test_account_email_preference_switches_1530.py::"
        "test_member_reads_toggles_and_persists_mouse_and_keyboard_changes",
        "playwright_tests/test_account_email_preference_switches_1530.py::"
        "test_failed_and_network_saves_leave_accessible_and_visual_state_unchanged",
    })
    issue_1531_owners = frozenset({
        "playwright_tests/test_questionnaire_accessibility_1531.py::"
        "test_member_submits_a_single_choice_through_its_named_group",
        "playwright_tests/test_questionnaire_accessibility_1531.py::"
        "test_member_saves_labelled_other_details",
        "playwright_tests/test_questionnaire_accessibility_1531.py::"
        "test_required_question_error_names_the_blocked_control",
        "playwright_tests/test_questionnaire_accessibility_1531.py::"
        "test_onboarding_text_help_describes_its_labelled_control",
        "playwright_tests/test_questionnaire_accessibility_1531.py::"
        "test_member_saves_multiple_choices_from_one_named_group",
        "playwright_tests/test_questionnaire_accessibility_1531.py::"
        "test_staff_creates_questionnaire_with_labelled_fields_and_title_error",
        "playwright_tests/test_questionnaire_accessibility_1531.py::"
        "test_staff_authors_scale_question_with_named_min_and_max",
        "playwright_tests/test_questionnaire_accessibility_1531.py::"
        "test_staff_adds_labelled_custom_question_to_only_one_member",
        "playwright_tests/test_questionnaire_accessibility_1531.py::"
        "test_keyboard_user_selects_choice_and_submits",
    })
    issue_1506_owners = frozenset({
        "playwright_tests/test_studio_campaigns.py::"
        "TestStaffSeesNeedsAttentionAfterRelayQueueFailure::"
        "test_relay_queue_timeout_leaves_needs_attention_not_sending",
        "playwright_tests/test_studio_campaigns.py::"
        "TestStaffRetriesFailedRecipient::"
        "test_retry_failed_recipient_can_finish_the_campaign",
        "playwright_tests/test_studio_campaigns.py::"
        "TestStaffAssumesAmbiguousWithoutResend::"
        "test_assume_delivered_does_not_create_email_log",
        "playwright_tests/test_studio_campaigns.py::"
        "TestStaffSeesFrozenAudience::"
        "test_late_joiner_is_not_listed_on_recipients",
        "playwright_tests/test_studio_campaigns.py::"
        "TestStaffSeesSkippedSnapshotAsSent::"
        "test_unsubscribed_snapshot_completes_as_sent",
    })
    issue_1551_owners = frozenset({
        "playwright_tests/test_articles_blog.py::TestBlogBrowserSmoke::"
        "test_staff_edits_article_from_public_page_in_studio",
        "playwright_tests/test_studio_edit_button.py::"
        "TestStudioEditButtonOnEventDetail::test_main_member_has_no_operator_escape_hatch",
        "playwright_tests/test_studio_user_detail_layout_586.py::"
        "TestUserDetailLayout586::test_merge_accounts_lands_on_studio_merge_page",
        "playwright_tests/test_studio_user_detail_layout_586.py::"
        "TestUserDetailLayout586::test_unlinked_slack_id_stays_in_studio",
        "playwright_tests/test_content_comment_notifications.py::"
        "TestOperatorLinksThenNotifies::"
        "test_studio_linking_enables_future_notifications",
        "playwright_tests/test_video_player.py::"
        "TestScenario10StudioTimestampEditor::"
        "test_staff_adds_timestamps_to_recording_in_studio",
    })
    ses_1552_owners = frozenset({
        "playwright_tests/test_studio_ses_events_1552.py::"
        "test_keyboard_summary_card_opens_matching_global_queue",
        "playwright_tests/test_studio_ses_events_1552.py::"
        "test_campaign_without_linked_events_leads_to_recipient_diagnostics",
        "playwright_tests/test_studio_ses_events_1552.py::"
        "test_clear_event_filters_keeps_campaign_and_recovers_linked_event",
        "playwright_tests/test_studio_ses_events_1552.py::"
        "test_matched_identity_links_from_campaign_event_to_member",
    })
    issue_1515_owners = frozenset({
        "playwright_tests/test_password_validators_1515.py::"
        "TestPasswordValidatorJourneys::"
        "test_visitor_cannot_register_with_common_password",
        "playwright_tests/test_password_validators_1515.py::"
        "TestPasswordValidatorJourneys::"
        "test_visitor_cannot_register_with_numeric_password",
        "playwright_tests/test_password_validators_1515.py::"
        "TestPasswordValidatorJourneys::"
        "test_visitor_cannot_register_with_email_as_password",
        "playwright_tests/test_password_validators_1515.py::"
        "TestPasswordValidatorJourneys::"
        "test_member_cannot_change_to_common_password",
        "playwright_tests/test_password_validators_1515.py::"
        "TestPasswordValidatorJourneys::"
        "test_member_changes_to_strong_password_and_signs_in",
        "playwright_tests/test_password_validators_1515.py::"
        "TestPasswordValidatorJourneys::"
        "test_reset_link_rejects_numeric_password",
        "playwright_tests/test_password_validators_1515.py::"
        "TestPasswordValidatorJourneys::"
        "test_reset_link_sets_strong_password_and_signs_in",
    })
    issue_1516_owners = frozenset({
        "playwright_tests/test_auth_throttle_1516.py::"
        "TestAuthThrottleJourneys::"
        "test_visitor_who_mistypes_password_is_asked_to_wait",
        "playwright_tests/test_auth_throttle_1516.py::"
        "TestAuthThrottleJourneys::"
        "test_throttled_login_does_not_block_first_newsletter_subscribe",
        "playwright_tests/test_auth_throttle_1516.py::"
        "TestAuthThrottleJourneys::"
        "test_visitor_who_hammers_account_creation_is_asked_to_wait",
        "playwright_tests/test_auth_throttle_1516.py::"
        "TestAuthThrottleJourneys::"
        "test_reset_request_spam_is_told_to_wait_without_fake_success",
    })
    issue_1565_owners = frozenset({
        "playwright_tests/test_maven_welcome_slack_journey_1565.py::"
        "test_enrollee_follows_the_welcome_email_into_slack",
        "playwright_tests/test_maven_welcome_slack_journey_1565.py::"
        "test_support_reads_the_join_link_note_on_the_slack_step",
    })
    issue_1566_owners = frozenset({
        "playwright_tests/test_maven_attention_1566.py::"
        "test_staff_follows_distinct_dashboard_attention_to_maven_occurrences",
        "playwright_tests/test_maven_attention_1566.py::"
        "test_staff_distinguishes_fresh_failed_from_stalled_and_clears_empty_filter",
        "playwright_tests/test_maven_attention_1566.py::"
        "test_staff_reaches_old_exhausted_occurrence_with_attention_filter_preserved",
    })
    issue_1567_owners = frozenset({
        "playwright_tests/test_plain_text_email_1567.py::"
        "test_staff_previews_and_test_sends_markdown_campaign",
    })
    issue_1568_owners = frozenset({
        "playwright_tests/test_maven_occurrences_api_1568.py::"
        "test_staff_finds_alias_linked_failure_and_reads_the_step_ledger",
        "playwright_tests/test_maven_occurrences_api_1568.py::"
        "test_staff_retries_exhausted_welcome_and_attention_list_clears",
        "playwright_tests/test_maven_occurrences_api_1568.py::"
        "test_staff_gets_conflict_instead_of_duplicate_fresh_running_attempt",
        "playwright_tests/test_maven_occurrences_api_1568.py::"
        "test_non_staff_session_and_token_cannot_read_or_retry",
    })
    issue_1572_owners = frozenset({
        "playwright_tests/test_issue_1572_slack_channel_reconciliation.py::"
        "TestIssue1572SlackChannelReconciliation::test_main_account_copy_and_join_redirect",
        "playwright_tests/test_issue_1572_slack_channel_reconciliation.py::"
        "TestIssue1572SlackChannelReconciliation::test_staff_complete_result",
        "playwright_tests/test_issue_1572_slack_channel_reconciliation.py::"
        "TestIssue1572SlackChannelReconciliation::test_staff_partial_result",
        "playwright_tests/test_issue_1572_slack_channel_reconciliation.py::"
        "TestIssue1572SlackChannelReconciliation::"
        "test_nonstaff_studio_and_api_denials_are_side_effect_free",
    })
    issue_1557_owners = frozenset({
        "playwright_tests/test_event_recap.py::"
        "TestRecapReadyNotificationBrowserFlow::"
        "test_staff_publishes_verifies_and_announces_a_recap",
        "playwright_tests/test_event_recap.py::"
        "TestRecapReadyNotificationBrowserFlow::"
        "test_studio_explains_every_recap_ready_blocker",
        "playwright_tests/test_event_recap.py::"
        "TestRecapReadyNotificationBrowserFlow::"
        "test_registrant_follows_the_notification_to_the_recap_page",
        "playwright_tests/test_event_recap.py::"
        "TestRecapReadyNotificationBrowserFlow::"
        "test_only_active_exact_registrants_receive_the_recap_notice",
        "playwright_tests/test_event_recap.py::"
        "TestRecapReadyNotificationBrowserFlow::"
        "test_rerunning_the_action_reports_already_sent_without_duplicates",
        "playwright_tests/test_event_recap.py::"
        "TestRecapReadyNotificationBrowserFlow::"
        "test_zero_recipient_send_is_clear_and_successful",
    })
    issue_1540_owners = frozenset({
        "playwright_tests/test_schedule_reconciliation_1540.py::"
        "TestScheduleReconciliationWorkerBanner::"
        "test_staff_sees_degraded_banner_and_worker_content",
        "playwright_tests/test_schedule_reconciliation_1540.py::"
        "TestScheduleReconciliationWorkerBanner::test_ok_state_has_no_degraded_banner",
        "playwright_tests/test_schedule_reconciliation_1540.py::"
        "TestScheduleReconciliationWorkerBanner::test_successful_apply_clears_existing_banner",
        "playwright_tests/test_schedule_reconciliation_1540.py::"
        "TestScheduleReconciliationWorkerBanner::test_non_staff_cannot_open_worker_diagnostics",
    })
    issue_1541_owners = frozenset({
        "playwright_tests/test_studio_listing_query_encoding_1541.py::"
        "test_users_spaced_search_survives_tier_chip",
        "playwright_tests/test_studio_listing_query_encoding_1541.py::"
        "test_users_plus_ampersand_search_survives_slack_then_bounce",
        "playwright_tests/test_studio_listing_query_encoding_1541.py::"
        "test_users_csv_export_preserves_encoded_search_and_tag",
        "playwright_tests/test_studio_listing_query_encoding_1541.py::"
        "test_users_tag_clear_preserves_encoded_search_and_drops_page",
        "playwright_tests/test_studio_listing_query_encoding_1541.py::"
        "test_crm_ampersand_search_survives_status_chip",
        "playwright_tests/test_studio_listing_query_encoding_1541.py::"
        "test_crm_spaced_search_survives_pager",
        "playwright_tests/test_studio_listing_query_encoding_1541.py::"
        "test_lifecycle_chips_preserve_encoded_search_on_users_and_crm",
        "playwright_tests/test_studio_listing_query_encoding_1541.py::"
        "test_filtered_lists_keep_anonymous_redirect_and_nonstaff_forbidden",
    })
    issue_1589_owners = frozenset({
        "playwright_tests/test_course_code_annotations_1589.py::"
        "TestCourseCodeAnnotationsReader::"
        "test_reader_attaches_highlights_and_ordered_notes_to_each_block",
        "playwright_tests/test_course_code_annotations_1589.py::"
        "TestCourseCodeAnnotationsReader::"
        "test_keyboard_copy_uses_only_raw_code_and_ordinary_fence_stays_plain",
        "playwright_tests/test_course_code_annotations_1589.py::"
        "TestCourseCodeAnnotationsReader::"
        "test_mobile_notes_fit_reader_while_long_code_scrolls_and_copies",
    })

    issue_1591_owners = frozenset({
        "playwright_tests/test_email_greeting_no_name_1591.py::"
        "test_nameless_member_password_reset_uses_neutral_relay_context",
    })

    issue_2009_owners = frozenset({
        "playwright_tests/test_studio_relay_email_templates.py::"
        "test_staff_saves_previews_and_explicitly_publishes_relay_draft",
        "playwright_tests/test_studio_relay_email_templates.py::"
        "test_relay_preview_failure_is_safe_and_does_not_publish",
        "playwright_tests/test_studio_action_cells.py::"
        "TestStudioActionCells::test_email_template_row_has_one_relay_edit_action",
        "playwright_tests/test_series_email_previews_869.py::"
        "test_series_email_editor_previews_through_relay",
    })

    issue_1590_owners = frozenset({
        "playwright_tests/test_comment_dates_1590.py::"
        "test_us_locale_course_question_and_reply_use_day_first_semantic_dates",
        "playwright_tests/test_comment_dates_1590.py::"
        "test_timezone_boundary_changes_local_day_without_changing_format",
        "playwright_tests/test_comment_dates_1590.py::"
        "test_relative_thresholds_and_long_mobile_metadata_remain_readable",
    })

    issue_1593_owners = frozenset({
        "playwright_tests/test_maven_newsletter_opt_in_1593.py::"
        "test_enrollee_clicks_verify_and_is_both_verified_and_subscribed",
        "playwright_tests/test_maven_newsletter_opt_in_1593.py::"
        "test_enrollee_who_never_clicks_stays_off_the_newsletter",
        "playwright_tests/test_maven_newsletter_opt_in_1593.py::"
        "test_opting_in_then_leaving_takes_one_click_each_way",
        "playwright_tests/test_maven_newsletter_opt_in_1593.py::"
        "test_a_tampered_opt_in_link_fails_safely",
    })

    issue_1594_owners = frozenset({
        "playwright_tests/test_campaign_repermission_1594.py::"
        "test_staff_targets_unverified_users_and_reviews_the_safety_policy",
        "playwright_tests/test_campaign_repermission_1594.py::"
        "test_staff_proves_the_controlled_consent_action_before_release",
        "playwright_tests/test_campaign_repermission_1594.py::"
        "test_staff_starts_only_the_pilot_and_repeat_submission_is_idempotent",
        "playwright_tests/test_campaign_repermission_1594.py::"
        "test_staff_releases_one_safe_followup_wave",
        "playwright_tests/test_campaign_repermission_1594.py::"
        "test_staff_is_stopped_by_unsafe_feedback_and_can_open_evidence",
    })

    issue_1592_owners = frozenset({
        "playwright_tests/test_operator_comments_1592.py::"
        "test_operator_reply_is_escaped_and_idempotent_in_course_discussion",
    })

    issue_1732_owners = frozenset({
        "playwright_tests/test_maven_contact_tags_1732.py::"
        "test_ops_lead_segments_the_new_cohort_in_the_crm",
        "playwright_tests/test_maven_contact_tags_1732.py::"
        "test_support_sees_where_a_maven_member_came_from",
        "playwright_tests/test_maven_contact_tags_1732.py::"
        "test_marketing_scopes_a_cohort_only_campaign_from_the_tag",
        "playwright_tests/test_maven_contact_tags_1732.py::"
        "test_ops_removes_a_student_mid_cohort_and_the_cohort_comms_stop",
        "playwright_tests/test_maven_contact_tags_1732.py::"
        "test_returning_student_keeps_their_earlier_cohort_history",
        "playwright_tests/test_maven_contact_tags_1732.py::"
        "test_support_inspects_the_ledger_to_confirm_the_crm_tags_went_out",
        "playwright_tests/test_maven_contact_tags_1732.py::"
        "test_operator_recovers_an_occurrence_whose_tagging_step_failed",
        "playwright_tests/test_maven_contact_tags_1732.py::"
        "test_operator_onboards_a_second_maven_course_from_studio_settings",
    })

    issue_1737_owners = frozenset({
        "playwright_tests/test_studio_api_keys.py::"
        "TestOperatorMintsAKeyAndCopiesItOnce::"
        "test_empty_state_to_one_shot_plaintext_to_masked_row",
        "playwright_tests/test_studio_api_keys.py::"
        "TestMintedKeyWorksAgainstTheApiItWasMintedFor::"
        "test_scope_box_constrains_real_bearer_access",
        "playwright_tests/test_studio_api_keys.py::"
        "TestRevokeCutsRealAccess::"
        "test_revoking_through_the_list_kills_the_bearer_credential",
        "playwright_tests/test_studio_api_keys.py::"
        "TestRevokeIsReachableOnAnOperatorLaptop::"
        "test_revoke_is_on_screen_at_1280_and_1366",
        "playwright_tests/test_studio_api_keys.py::"
        "TestMemberKeysNeverSurfaceOnTheStaffPage::"
        "test_member_key_is_absent_and_its_revoke_url_404s",
        "playwright_tests/test_studio_api_keys.py::"
        "TestSidebarDiscovery::"
        "test_operations_sidebar_lists_api_keys_and_marks_it_current",
        "playwright_tests/test_studio_api_keys.py::"
        "TestCredentialPagesCrossReference::"
        "test_keys_and_tokens_link_to_each_other_in_both_directions",
        "playwright_tests/test_studio_api_keys.py::"
        "TestOperatorFixesARejectedKey::"
        "test_invalid_scope_keeps_the_typed_name_and_creates_nothing",
        "playwright_tests/test_studio_api_keys.py::"
        "TestStaffWithoutSuperuserCannotReachThePage::"
        "test_no_sidebar_entry_no_page_no_revoke",
    })

    issue_1725_owners = frozenset({
        "playwright_tests/test_workshop_theme_figures_1725.py::"
        "TestDarkModeFirstLoad::"
        "test_dark_reader_sees_the_dark_figure",
        "playwright_tests/test_workshop_theme_figures_1725.py::"
        "TestLightModeFirstLoad::"
        "test_light_reader_sees_the_light_figure",
        "playwright_tests/test_workshop_theme_figures_1725.py::"
        "TestToggleToDarkKeepsThePage::"
        "test_toggle_swaps_figure_with_no_reload",
        "playwright_tests/test_workshop_theme_figures_1725.py::"
        "TestToggleBackToLightPersists::"
        "test_toggle_back_and_reload_keeps_light",
        "playwright_tests/test_workshop_theme_figures_1725.py::"
        "TestTutorialPageFigureSwaps::"
        "test_tutorial_figure_swaps_in_place",
        "playwright_tests/test_workshop_theme_figures_1725.py::"
        "TestUnpairedScreenshotIgnoresTheme::"
        "test_single_screenshot_is_untouched",
        "playwright_tests/test_workshop_theme_figures_1725.py::"
        "TestMixedFigureAndScreenshot::"
        "test_two_images_visible_in_each_theme",
        "playwright_tests/test_workshop_theme_figures_1725.py::"
        "TestFigureKeepsAuthoredSize::"
        "test_figure_is_not_stretched_to_the_reading_column",
        "playwright_tests/test_workshop_theme_figures_1725.py::"
        "TestColdDarkLoadHasNoWhiteFlash::"
        "test_light_figure_is_hidden_the_moment_it_enters_the_dom",
        "playwright_tests/test_workshop_theme_figures_1725.py::"
        "TestOperatorResyncThemesStoredWorkshop::"
        "test_resync_replaces_the_stored_single_image_body",
    })

    issue_1720_owners = frozenset({
        "playwright_tests/test_workshop_tutorial_url_drop_1720.py::"
        "TestAnonymousFollowsOpenPageFromLanding::"
        "test_landing_page_row_click_lands_on_new_shape",
        "playwright_tests/test_workshop_tutorial_url_drop_1720.py::"
        "TestPrevNextReaderNavigation::"
        "test_next_and_prev_links_use_new_shape",
        "playwright_tests/test_workshop_tutorial_url_drop_1720.py::"
        "TestOldBookmarkedUrl404s::"
        "test_bare_slug_tutorial_path_404s_with_no_redirect",
        "playwright_tests/test_workshop_tutorial_url_drop_1720.py::"
        "TestDatedLegacyLinkStillRedirects::"
        "test_dated_tutorial_link_redirects_to_new_shape",
        "playwright_tests/test_workshop_tutorial_url_drop_1720.py::"
        "TestGatedVisitorTeaserAndUpgradePath::"
        "test_basic_member_on_main_gated_page_sees_upgrade_cta",
        "playwright_tests/test_workshop_tutorial_url_drop_1720.py::"
        "TestSyncFailsLoudlyOnVideoSlug::"
        "test_video_slugged_page_is_skipped_and_reported",
        "playwright_tests/test_workshop_tutorial_url_drop_1720.py::"
        "TestCourseUnitLinksToWorkshopPage::"
        "test_course_unit_link_to_workshop_page_uses_new_shape",
        "playwright_tests/test_workshop_tutorial_url_drop_1720.py::"
        "TestSiblingPageLinkResolution::"
        "test_sibling_md_link_resolves_to_new_shape",
        "playwright_tests/test_workshop_tutorial_url_drop_1720.py::"
        "TestSignInRoundTripOnNewShape::"
        "test_signin_returns_to_same_new_shape_url",
        "playwright_tests/test_workshop_tutorial_url_drop_1720.py::"
        "TestSitemapUsesNewShape::"
        "test_sitemap_contains_new_shape_and_omits_tutorial_and_dated",
    })

    issue_1724_owners = frozenset({
        "playwright_tests/test_friendly_404_page_1724.py::"
        "TestDeadWorkshopTutorialUrlShowsWorkshopLink::"
        "test_dead_tutorial_url_links_to_the_still_live_workshop",
        "playwright_tests/test_friendly_404_page_1724.py::"
        "TestArbitraryDeadUrlShowsGenericHomepageCta::"
        "test_arbitrary_dead_url_has_no_workshop_link_and_returns_home",
        "playwright_tests/test_friendly_404_page_1724.py::"
        "TestGoBackReturnsToThePreviousPage::"
        "test_go_back_uses_history_from_this_site_else_homepage",
    })

    template_comment_guard_owners = frozenset()

    device_login_owners = frozenset({
        "playwright_tests/test_device_login.py::test_staff_device_login_browser_flow",
        "playwright_tests/test_device_login.py::test_non_staff_device_login_refusal",
        "playwright_tests/test_device_login.py::test_anonymous_device_page_redirects_to_login",
    })

    issue_1736_owners = frozenset({
        "playwright_tests/test_studio_user_merge.py::"
        "TestRevokedPackageApiKeyIsReported::"
        "test_preview_warns_then_confirm_kills_the_key",
    })

    issue_1745_owners = frozenset({
        "playwright_tests/test_merge_credential_consequence_1745.py::"
        "TestPreviewWarnsBeforeConfirming::"
        "test_preview_explains_the_cost_of_the_revoked_keys",
        "playwright_tests/test_merge_credential_consequence_1745.py::"
        "TestResultTellsOperatorToReplaceTheKey::"
        "test_confirm_flips_the_warning_to_the_past_tense",
        "playwright_tests/test_merge_credential_consequence_1745.py::"
        "TestOrdinaryDuplicatesAreNotWarned::"
        "test_all_zero_counters_render_no_warning",
        "playwright_tests/test_merge_credential_consequence_1745.py::"
        "TestDeletedOperatorTokenLeavesNoTrace::"
        "test_deleted_note_replaces_the_security_history_note",
        "playwright_tests/test_merge_credential_consequence_1745.py::"
        "TestAllThreeFamiliesShareOneWarning::"
        "test_one_consequence_block_before_and_after_the_merge",
        "playwright_tests/test_merge_credential_consequence_1745.py::"
        "TestAdminActiveCheckboxWarning::"
        "test_superuser_reads_the_help_text_then_proves_it_true",
    })

    issue_1770_owners = frozenset({
        "playwright_tests/test_course_syllabus_1770.py::"
        "test_mobile_visitor_opens_nested_topic_and_lesson_with_keyboard",
        "playwright_tests/test_course_syllabus_1770.py::"
        "test_python_and_buildcamp_use_shared_top_level_syllabus_row_geometry",
    })

    issue_1949_owners = frozenset({
        "playwright_tests/test_studio_crm_calls_1949.py::"
        "TestCallsListAndEdit::"
        "test_list_shows_row_and_edit_round_trip",
        "playwright_tests/test_studio_crm_calls_1949.py::"
        "TestCRMOneHopNav::"
        "test_non_staff_menu_has_no_crm_item",
        "playwright_tests/test_studio_crm_calls_1949.py::"
        "TestCRMOneHopNav::"
        "test_mobile_menu_links_to_crm",
        "playwright_tests/test_studio_crm_calls_1949.py::"
        "TestLogCallFlow::"
        "test_log_call_from_contact_detail_round_trip",
        "playwright_tests/test_studio_crm_calls_1949.py::"
        "TestCRMOneHopNav::"
        "test_desktop_account_menu_links_to_crm",
        "playwright_tests/test_studio_crm_calls_1949.py::"
        "TestRecentQASection::"
        "test_qa_entries_with_links_and_empty_state",
        "playwright_tests/test_studio_crm_calls_1949.py::"
        "TestCallsAccessControl::"
        "test_anonymous_redirects_to_login",
    })

    issue_1777_owners = frozenset({
        "playwright_tests/test_project_submission_form_1777.py::"
        "test_dated_attempt_submit_shows_shared_form_and_round_trips",
        "playwright_tests/test_project_submission_form_1777.py::"
        "test_undated_submit_shows_shared_form_and_round_trips",
    })

    issue_1778_owners = frozenset({
        "playwright_tests/test_homework_steps_1778.py::"
        "test_failed_autosave_blocks_step_link_without_losing_choice",
        "playwright_tests/test_homework_steps_1778.py::"
        "test_learner_saves_resumes_and_submits_from_review",
        "playwright_tests/test_homework_steps_1778.py::"
        "test_sidebar_exit_saves_latest_dirty_choice_before_navigation",
        "playwright_tests/test_homework_learning_public.py::"
        "test_public_links_are_configurable_saved_and_submitted",
    })

    session_join_window_owners = frozenset({
        "playwright_tests/test_session_unit_join_window.py::"
        "test_cohort_member_joins_live_session_from_the_unit",
    })

    onboarding_edit_answers_owners = frozenset({
        "playwright_tests/test_onboarding_802.py::TestCompleteAndResume::"
        "test_member_edits_answers_after_submitting_empty",
    })

    issue_1696_owners = frozenset({
        "playwright_tests/test_homework_steps_1778.py::"
        "test_self_paced_learner_sees_results_after_submit_and_cannot_resubmit",
    })

    issue_1781_owners = frozenset({
        "playwright_tests/test_course_reader_scoped_sidebar.py::"
        "test_scoped_sidebar_opens_current_topic_and_scrolls_independently",
    })

    issue_1782_owners = frozenset({
        "playwright_tests/test_course_home_1783.py::"
        "test_learner_uses_current_module_card_and_next_session",
    })

    issue_1802_owners = frozenset({
        "playwright_tests/test_articles_blog.py::"
        "TestBlogBrowserSmoke::test_uuid_share_link_follows_article_after_slug_change",
    })

    issue_1833_owners = frozenset({
        "playwright_tests/test_section_anchors_1833.py::test_member_follows_share_link_to_lesson_section",
        "playwright_tests/test_section_anchors_1833.py::test_reader_opens_direct_article_section_and_follows_body_link",
        "playwright_tests/test_section_anchors_1833.py::test_author_custom_heading_id_keeps_working",
        "playwright_tests/test_section_anchors_1833.py::test_reader_jumps_to_second_identically_named_section",
        "playwright_tests/test_section_anchors_1833.py::test_visitor_signs_in_from_gated_lesson_and_returns_to_section",
        "playwright_tests/test_section_anchors_1833.py::test_saved_section_does_not_hijack_other_pages",
        "playwright_tests/test_section_anchors_1833.py::test_expired_pending_section_is_ignored",
        "playwright_tests/test_section_anchors_1833.py::test_member_copies_section_link_with_hover_affordance",
        "playwright_tests/test_section_anchors_1833.py::test_keyboard_user_reaches_section_link",
        "playwright_tests/test_section_anchors_1833.py::test_hover_link_skips_member_notes_and_keeps_heading_layout",
        "playwright_tests/test_section_anchors_1833.py::test_section_link_clears_header_with_announcement_banner",
        "playwright_tests/test_section_anchors_1833.py::test_event_description_section_link",
        "playwright_tests/test_section_anchors_1833.py::test_section_link_stays_on_target_while_lazy_image_above_loads",
        "playwright_tests/test_section_anchors_1833.py::test_foreign_script_scroll_releases_pin_during_image_load",
        "playwright_tests/test_section_anchors_1833.py::test_wheel_releases_pin_while_lazy_image_loads",
        "playwright_tests/test_section_anchors_1833.py::test_phone_reader_taps_visible_section_link_and_shares_it",
        "playwright_tests/test_section_anchors_1833.py::test_phone_long_heading_wraps_with_its_section_link",
    })

    issue_1597_owners = frozenset({
        "playwright_tests/test_event_transcript_recap.py::"
        "TestStudioTranscriptPanel::"
        "test_staff_sees_stored_status_drafted_notes_and_sync_action",
        "playwright_tests/test_event_transcript_recap.py::"
        "TestStudioTranscriptPanel::"
        "test_unavailable_transcript_hides_recap_draft",
        "playwright_tests/test_event_transcript_recap.py::"
        "TestPublicRecapAfterAutoDraft::"
        "test_anonymous_visitor_reads_drafted_recap_with_recording",
        "playwright_tests/test_event_transcript_recap.py::"
        "TestPublicRecapAfterAutoDraft::"
        "test_unavailable_transcript_means_no_public_recap",
        "playwright_tests/test_event_transcript_recap.py::"
        "TestSyncTranscriptActionFlow::"
        "test_staff_sync_requeues_and_reports_via_message",
    })

    issue_1539_owners = frozenset({
        "playwright_tests/test_studio_settings_observability.py::"
        "TestStudioSettingsObservability::"
        "test_staff_disables_logfire_and_is_still_told_to_restart",
        "playwright_tests/test_studio_settings_observability.py::"
        "TestStudioSettingsObservability::"
        "test_saving_site_settings_does_not_show_logfire_restart_message",
        "playwright_tests/test_studio_settings_observability.py::"
        "TestStudioSettingsObservability::"
        "test_non_staff_member_cannot_open_observability_settings",
    })

    issue_1542_owners = frozenset({
        "playwright_tests/test_studio_course_access.py::"
        "TestResponsiveCourseRecordLists::"
        "test_desktop_enrollments_list_each_student_and_action_once",
        "playwright_tests/test_studio_course_access.py::"
        "TestResponsiveCourseRecordLists::"
        "test_desktop_unenroll_has_no_hidden_duplicate_form",
        "playwright_tests/test_studio_course_access.py::"
        "TestResponsiveCourseRecordLists::"
        "test_desktop_access_lists_grant_and_purchase_once",
        "playwright_tests/test_studio_course_access.py::"
        "TestResponsiveCourseRecordLists::"
        "test_purchased_access_has_one_explanation_and_no_revoke",
        "playwright_tests/test_studio_course_access.py::"
        "TestResponsiveCourseRecordLists::"
        "test_empty_enrollments_keep_form_and_one_shared_empty_state",
        "playwright_tests/test_studio_course_access.py::"
        "TestResponsiveCourseRecordLists::"
        "test_non_staff_cannot_open_enrollment_or_access_lists",
    })

    issue_1544_owners = frozenset({
        "playwright_tests/test_plan_markdown_client_1544.py::"
        "TestSharedPlanMarkdownModule::"
        "test_renders_supported_markdown_and_keeps_unsafe_values_inert",
        "playwright_tests/test_plan_markdown_client_1544.py::"
        "TestMemberPlanMarkdownEdits::"
        "test_pre_sprint_action_matches_server_render_after_reload",
        "playwright_tests/test_plan_markdown_client_1544.py::"
        "TestMemberPlanMarkdownEdits::"
        "test_client_rerender_does_not_execute_script_or_javascript_link",
        "playwright_tests/test_plan_markdown_client_1544.py::"
        "TestMemberPlanMarkdownEdits::"
        "test_goal_markdown_is_visible_to_owner_and_teammate",
        "playwright_tests/test_plan_markdown_client_1544.py::"
        "TestMemberPlanMarkdownEdits::"
        "test_checkpoint_save_prefers_server_description_html",
        "playwright_tests/test_plan_markdown_client_1544.py::"
        "TestStudioPlanMarkdownEdit::"
        "test_staff_checkpoint_markdown_matches_after_reload",
    })

    issue_1556_owners = frozenset({
        "playwright_tests/test_studio_privacy_deletion_1556.py::"
        "test_superuser_follows_handoff_and_deletes_eligible_account",
        "playwright_tests/test_studio_privacy_deletion_1556.py::"
        "test_staff_reviewer_can_inspect_but_cannot_execute",
        "playwright_tests/test_studio_privacy_deletion_1556.py::"
        "test_active_subscription_is_a_truthful_retryable_blocker",
        "playwright_tests/test_studio_privacy_deletion_1556.py::"
        "test_protected_staff_account_cannot_be_deleted",
        "playwright_tests/test_studio_privacy_deletion_1556.py::"
        "test_stale_request_cannot_be_retargeted",
        "playwright_tests/test_studio_privacy_deletion_1556.py::"
        "test_two_tabs_converge_on_one_irreversible_action",
        "playwright_tests/test_studio_privacy_deletion_1556.py::"
        "test_known_confirmation_failure_is_visible_and_recoverable",
        "playwright_tests/test_studio_privacy_deletion_1556.py::"
        "test_unknown_confirmation_outcome_disables_resend",
    })

    issue_1677_owners = frozenset({
        "playwright_tests/test_reader_band_1677.py::"
        "TestPayingMemberCourseUnitDesktopGap::"
        "test_desktop_gap_reflects_py_8_not_lg_py_12",
        "playwright_tests/test_reader_band_1677.py::"
        "TestPayingMemberCourseUnitDesktopGap::"
        "test_mobile_progress_bar_and_breadcrumb_rhythm_unchanged",
        "playwright_tests/test_reader_band_1677.py::"
        "TestAnonymousFreeWorkshopTutorial::"
        "test_ungated_desktop_and_mobile_render_without_regression",
        "playwright_tests/test_reader_band_1677.py::"
        "TestGatedWorkshopTutorial::"
        "test_gated_card_renders_correctly_below_tightened_band_desktop",
        "playwright_tests/test_reader_band_1677.py::"
        "TestGatedWorkshopTutorial::"
        "test_gated_mobile_nav_toggle_still_renders",
        "playwright_tests/test_reader_band_1677.py::"
        "TestStaffEditInStudioButtonUnaffected::"
        "test_edit_in_studio_button_floats_correctly",
    })

    issue_1688_owners = frozenset({
        "playwright_tests/test_member_topics_1688.py::"
        "test_anonymous_reads_topic_from_search_and_follows_related",
        "playwright_tests/test_member_topics_1688.py::"
        "test_anonymous_explores_hub_grid_and_opens_topic",
        "playwright_tests/test_member_topics_1688.py::"
        "test_anonymous_follows_membership_cta_from_topic",
        "playwright_tests/test_member_topics_1688.py::"
        "test_anonymous_follows_buildcamp_and_workshops_ctas",
        "playwright_tests/test_member_topics_1688.py::"
        "test_free_member_reads_full_page_without_upsell_friction",
        "playwright_tests/test_member_topics_1688.py::"
        "test_draft_topic_stays_hidden",
        "playwright_tests/test_member_topics_1688.py::"
        "test_topics_urls_in_the_sitemap",
    })

    issue_1719_owners = frozenset({
        "playwright_tests/test_guest_layout_polish_1190.py::"
        "test_courses_two_card_catalog_grid_stays_left_aligned",
        "playwright_tests/test_guest_layout_polish_1190.py::"
        "test_courses_one_card_filtered_catalog_grid_stays_left_aligned",
        "playwright_tests/test_guest_layout_polish_1190.py::"
        "test_courses_sold_separately_single_card_grid_stays_left_aligned",
        "playwright_tests/test_guest_layout_polish_1190.py::"
        "test_courses_six_card_catalog_keeps_three_column_grid",
        "playwright_tests/test_guest_layout_polish_1190.py::"
        "test_courses_low_count_grid_unaffected_on_mobile_viewport",
    })

    issue_1815_owners = frozenset({
        "playwright_tests/test_analytics_consent_1164.py::"
        "TestAnalyticsConsent::"
        "test_visible_panel_page_clearance_tracks_measured_panel_height",
        "playwright_tests/test_member_topic_links_1815.py::"
        "test_anonymous_follows_resolved_body_link_to_its_topic",
        "playwright_tests/test_member_topic_links_1815.py::"
        "test_unresolvable_body_link_renders_as_plain_text",
    })

    issue_1846_owners = frozenset({
        "playwright_tests/test_member_api_docs_offline_1846.py::"
        "TestMemberApiDocsSelfHosted::test_docs_render_with_every_external_host_blocked",
        "playwright_tests/test_member_api_docs_offline_1846.py::"
        "TestMemberApiDocsSelfHosted::test_docs_stay_interactive_with_every_external_host_blocked",
    })

    issue_1897_owners = frozenset({
        "playwright_tests/test_homework_step_qa_1897.py::"
        "test_all_questions_homework_keeps_one_page_thread",
        "playwright_tests/test_homework_step_qa_1897.py::"
        "test_instructor_notification_opens_the_step_page",
        "playwright_tests/test_homework_step_qa_1897.py::"
        "test_intro_has_its_own_thread_without_unit_thread_leftovers",
        "playwright_tests/test_homework_step_qa_1897.py::"
        "test_learning_in_public_and_review_have_no_live_qa",
        "playwright_tests/test_homework_step_qa_1897.py::"
        "test_lesson_thread_does_not_mix_with_homework_steps",
        "playwright_tests/test_homework_step_qa_1897.py::"
        "test_question_comment_is_visible_only_on_its_step",
    })

    issue_1906_owners = frozenset({
        "playwright_tests/test_api_docs_offline_1906.py::"
        "TestApiDocsSelfHosted::test_docs_render_with_every_external_host_blocked",
    })

    issue_1894_owners = frozenset({
        "playwright_tests/test_comment_moderation_1894.py::"
        "test_staff_sees_edit_delete_on_every_card_and_member_does_not",
        "playwright_tests/test_comment_moderation_1894.py::"
        "test_staff_edit_save_rewrites_body_and_shows_edited_marker",
        "playwright_tests/test_comment_moderation_1894.py::"
        "test_staff_cancel_and_blank_save_leave_original_body",
        "playwright_tests/test_comment_moderation_1894.py::"
        "test_staff_delete_confirm_hides_card_updates_count_and_member_reload",
        "playwright_tests/test_comment_moderation_1894.py::"
        "test_staff_delete_cancel_keeps_comment_untouched",
        "playwright_tests/test_comment_moderation_1894.py::"
        "test_staff_delete_reply_keeps_parent_visible",
        "playwright_tests/test_comment_moderation_1894.py::"
        "test_staff_moderates_lesson_thread_and_homework_thread_stays_intact",
    })

    issue_1716_owners = frozenset({
        "playwright_tests/test_skill_gap_1716.py::"
        "test_free_member_maps_background_to_next_steps",
        "playwright_tests/test_skill_gap_1716.py::"
        "test_anonymous_visitor_is_asked_to_sign_in",
    })

    issue_1795_owners = frozenset({
        "playwright_tests/test_course_schedule_timezone_1795.py::"
        "test_first_visit_localizes_in_place_and_matches_linked_pages",
        "playwright_tests/test_course_schedule_timezone_1795.py::"
        "test_failed_backfill_still_localizes_attempt_header_consistently",
        "playwright_tests/test_course_schedule_timezone_1795.py::"
        "test_saved_preference_wins_over_browser_zone",
        "playwright_tests/test_course_schedule_timezone_1795.py::"
        "test_anonymous_preview_localizes_without_preference_save",
        "playwright_tests/test_course_schedule_timezone_1795.py::"
        "test_no_javascript_or_invalid_detection_keeps_labeled_fallback",
    })

    issue_1926_owners = frozenset({
        "playwright_tests/test_staff_comment_alerts_1926.py::"
        "test_admin_hears_about_lesson_question_and_answers_it",
        "playwright_tests/test_staff_comment_alerts_1926.py::"
        "test_homework_step_alert_links_to_that_step",
        "playwright_tests/test_staff_comment_alerts_1926.py::"
        "test_workshop_reply_alert_names_parent_author_and_workshop",
        "playwright_tests/test_staff_comment_alerts_1926.py::"
        "test_comment_survives_slack_outage",
        "playwright_tests/test_staff_comment_alerts_1926.py::"
        "test_admin_pauses_and_resumes_alerts_in_studio",
        "playwright_tests/test_staff_comment_alerts_1926.py::"
        "test_alerts_fall_back_then_route_to_dedicated_channel",
        "playwright_tests/test_staff_comment_alerts_1926.py::"
        "test_member_owned_threads_never_reach_staff_channel",
        "playwright_tests/test_staff_comment_alerts_1926.py::"
        "test_long_tricky_comment_has_safe_truncated_preview",
        "playwright_tests/test_staff_comment_alerts_1926.py::"
        "test_linked_instructor_keeps_bell_alongside_team_alert",
    })

    issue_1917_owners = frozenset({
        "playwright_tests/test_homework_deadline_1917.py::"
        "test_cohort_learner_submits_after_the_deadline",
        "playwright_tests/test_homework_deadline_1917.py::"
        "test_draft_autosave_works_after_the_deadline",
        "playwright_tests/test_homework_deadline_1917.py::"
        "test_submitted_learner_updates_submission_after_the_deadline",
        "playwright_tests/test_homework_deadline_1917.py::"
        "test_operator_closed_stepper_is_read_only_without_deadline_claim",
        "playwright_tests/test_homework_deadline_1917.py::"
        "test_self_paced_homework_is_unchanged",
    })

    issue_1923_owners = frozenset({
        "playwright_tests/test_homework_time_spent_1923.py::"
        "test_first_time_learner_sees_empty_time_spent_fields",
        "playwright_tests/test_homework_time_spent_1923.py::"
        "test_blank_time_spent_is_stored_as_not_provided",
        "playwright_tests/test_homework_time_spent_1923.py::"
        "test_explicit_zero_is_stored_and_shown_as_zero",
        "playwright_tests/test_homework_time_spent_1923.py::"
        "test_fractional_hours_come_back_as_typed",
        "playwright_tests/test_homework_time_spent_1923.py::"
        "test_learner_clears_a_saved_time_estimate",
        "playwright_tests/test_homework_time_spent_1923.py::"
        "test_draft_with_blank_time_spent_resumes_empty",
        "playwright_tests/test_homework_time_spent_1923.py::"
        "test_negative_hours_are_rejected_then_blank_submits",
        "playwright_tests/test_homework_time_spent_1923.py::"
        "test_closed_homework_shows_no_answer_saved_not_zero",
    })

    issue_1918_owners = frozenset({
        "playwright_tests/test_pods_1918.py::"
        "test_buildcamp_student_starts_a_pod_of_one",
        "playwright_tests/test_pods_1918.py::"
        "test_student_adds_weekly_availability_in_her_own_timezone",
        "playwright_tests/test_pods_1918.py::"
        "test_pod_members_see_suggestions_that_respect_every_timezone",
        "playwright_tests/test_pods_1918.py::"
        "test_pod_moves_to_slack_through_a_public_channel",
        "playwright_tests/test_pods_1918.py::"
        "test_basic_member_in_a_pod_understands_why_slack_is_not_offered",
        "playwright_tests/test_pods_1918.py::"
        "test_someone_outside_the_cohort_cannot_see_its_pods",
        "playwright_tests/test_pods_1918.py::"
        "test_admin_creates_a_pod_in_studio_for_paired_students",
        "playwright_tests/test_pods_1918.py::"
        "test_pods_stay_hidden_until_the_course_is_enabled",
    })

    issue_1925_owners = frozenset({
        "playwright_tests/test_homework_qa_scope_1925.py::"
        "test_learner_reviewing_reads_the_earlier_discussion_read_only",
        "playwright_tests/test_homework_qa_scope_1925.py::"
        "test_review_stays_clean_without_earlier_discussion",
        "playwright_tests/test_homework_qa_scope_1925.py::"
        "test_comments_from_review_and_lip_threads_survive_in_the_archive",
        "playwright_tests/test_homework_qa_scope_1925.py::"
        "test_staff_hides_a_leftover_spoiler_from_the_archive",
        "playwright_tests/test_homework_qa_scope_1925.py::"
        "test_instructor_notification_for_an_intro_question_opens_intro",
        "playwright_tests/test_homework_qa_scope_1925.py::"
        "test_cohort_learner_sees_the_same_intro_thread",
    })

    issue_1924_owners = frozenset({
        "playwright_tests/test_homework_step_checks_1924.py::"
        "test_learner_working_through_homework_sees_answered_questions_ticked_off",
        "playwright_tests/test_homework_step_checks_1924.py::"
        "test_sidebar_jump_autosaves_and_marks_the_answer",
        "playwright_tests/test_homework_step_checks_1924.py::"
        "test_skipped_question_stays_open_until_answered",
        "playwright_tests/test_homework_step_checks_1924.py::"
        "test_clearing_an_answer_removes_the_check",
        "playwright_tests/test_homework_step_checks_1924.py::"
        "test_submitted_learner_still_sees_answered_questions_checked",
        "playwright_tests/test_homework_step_checks_1924.py::"
        "test_phone_learner_finds_the_unanswered_question_from_the_pills",
        "playwright_tests/test_homework_step_checks_1924.py::"
        "test_learning_in_public_is_ticked_once_a_link_is_saved",
        "playwright_tests/test_homework_step_checks_1924.py::"
        "test_closed_homework_checks_match_the_accepted_submission",
        "playwright_tests/test_homework_step_checks_1924.py::"
        "test_screen_reader_hears_which_steps_are_done",
    })

    issue_1927_owners = frozenset({
        "playwright_tests/test_pods_polish_1927.py::"
        "test_pod_member_reads_suggested_times_knowing_who_has_no_availability",
        "playwright_tests/test_pods_polish_1927.py::"
        "test_mike_adds_availability_and_the_pod_sees_an_everyone_fits_time",
        "playwright_tests/test_pods_polish_1927.py::"
        "test_pod_member_compares_genuinely_different_suggested_times",
    })
    issue_1929_owners = frozenset({
        "playwright_tests/test_studio_search_effective_tier_1929.py::"
        "test_long_email_wraps_inside_sidebar_and_keyboard_opens_user",
        "playwright_tests/test_studio_search_effective_tier_1929.py::"
        "test_active_override_label_matches_user_detail_pill",
        "playwright_tests/test_studio_search_effective_tier_1929.py::"
        "test_lapsed_override_shows_base_tier",
        "playwright_tests/test_studio_search_effective_tier_1929.py::"
        "test_member_without_override_shows_subscription_tier",
        "playwright_tests/test_studio_search_effective_tier_1929.py::"
        "test_phone_sized_drawer_search_wraps_long_email",
        "playwright_tests/test_studio_search_effective_tier_1929.py::"
        "test_quick_jump_shows_override_label_and_enter_opens_user",
        "playwright_tests/test_studio_search_effective_tier_1929.py::"
        "test_event_roster_and_csv_show_effective_tier",
        "playwright_tests/test_studio_search_effective_tier_1929.py::"
        "test_coexisting_grants_show_strongest_tier_across_pages",
    })

    issue_1919_owners = frozenset({
        "playwright_tests/test_pod_meetings_1919.py::"
        "test_pod_member_proposes_a_weekly_meeting_from_a_suggested_time",
        "playwright_tests/test_pod_meetings_1919.py::"
        "test_second_member_confirms_and_the_pod_gets_its_four_weekly_meetings",
        "playwright_tests/test_pod_meetings_1919.py::"
        "test_member_cant_make_it_and_the_pod_moves_it_to_the_next_best_time",
        "playwright_tests/test_pod_meetings_1919.py::"
        "test_member_moves_the_rest_of_the_series_to_a_new_weekly_time",
        "playwright_tests/test_pod_meetings_1919.py::"
        "test_pod_adds_its_call_link_and_joins_when_the_meeting_starts",
        "playwright_tests/test_pod_meetings_1919.py::"
        "test_pod_records_whether_past_meetings_happened",
        "playwright_tests/test_pod_meetings_1919.py::"
        "test_pod_cannot_plan_more_meetings_than_agreed",
        "playwright_tests/test_pod_meetings_1919.py::"
        "test_series_across_a_clock_change_warns_the_member_whose_time_shifts",
        "playwright_tests/test_pod_meetings_1919.py::"
        "test_member_schedules_meeting_2_at_the_same_weekly_time_after_a_one_off_first_meeting",
        "playwright_tests/test_pod_meetings_1919.py::"
        "test_outsider_cannot_see_or_act_on_pod_meetings",
        "playwright_tests/test_pod_meetings_1919.py::"
        "test_staff_schedules_pod_meetings_from_studio",
    })

    issue_1933_owners = frozenset({
        "playwright_tests/test_tier_override_consistency_1933.py::"
        "test_stacked_member_shows_premium_on_every_studio_surface",
        "playwright_tests/test_tier_override_consistency_1933.py::"
        "test_api_reports_the_tier_the_member_can_actually_read",
        "playwright_tests/test_tier_override_consistency_1933.py::"
        "test_revoking_premium_grant_falls_back_to_maven_basic",
        "playwright_tests/test_tier_override_consistency_1933.py::"
        "test_leftover_comp_on_main_member_is_not_counted_or_badged",
        "playwright_tests/test_tier_override_consistency_1933.py::"
        "test_users_csv_export_matches_the_screen",
        "playwright_tests/test_tier_override_consistency_1933.py::"
        "test_comped_counts_include_only_overrides_that_raise_access",
        "playwright_tests/test_tier_override_consistency_1933.py::"
        "test_roster_columns_stay_inside_their_cells_at_laptop_widths",
        "playwright_tests/test_tier_override_consistency_1933.py::"
        "test_phone_roster_shows_stacked_cards_with_override",
    })

    issue_1936_owners = frozenset({
        "playwright_tests/test_studio_roster_width_and_ineffective_overrides_1936.py::"
        "test_laptop_roster_spans_full_width_with_every_column_visible",
        "playwright_tests/test_studio_roster_width_and_ineffective_overrides_1936.py::"
        "test_operator_filters_laptop_roster_to_one_attendee_and_opens_them",
        "playwright_tests/test_studio_roster_width_and_ineffective_overrides_1936.py::"
        "test_tablet_and_phone_widths_read_the_roster_as_cards",
        "playwright_tests/test_studio_roster_width_and_ineffective_overrides_1936.py::"
        "test_feedback_panel_spans_the_same_full_width_as_the_roster",
        "playwright_tests/test_studio_roster_width_and_ineffective_overrides_1936.py::"
        "test_operator_finds_leftover_grants_that_raise_nobody",
        "playwright_tests/test_studio_roster_width_and_ineffective_overrides_1936.py::"
        "test_operator_revokes_a_leftover_grant_and_stays_on_the_filter",
        "playwright_tests/test_studio_roster_width_and_ineffective_overrides_1936.py::"
        "test_effective_view_lists_only_comps_that_raise_access",
        "playwright_tests/test_studio_roster_width_and_ineffective_overrides_1936.py::"
        "test_clean_state_once_every_leftover_is_revoked",
        "playwright_tests/test_studio_roster_width_and_ineffective_overrides_1936.py::"
        "test_leftover_grant_counts_again_after_the_paid_tier_lapses",
        "playwright_tests/test_studio_roster_width_and_ineffective_overrides_1936.py::"
        "test_member_cannot_reach_the_tier_override_cleanup_list",
    })

    issue_1934_owners = frozenset({
        "playwright_tests/test_pod_meetings_polish_1934.py::"
        "test_student_proposes_a_time_and_understands_what_confirms_it",
        "playwright_tests/test_pod_meetings_polish_1934.py::"
        "test_quiet_member_answers_a_proposal_from_the_dashboard",
        "playwright_tests/test_pod_meetings_polish_1934.py::"
        "test_student_who_already_answered_is_not_nagged_on_the_dashboard",
        "playwright_tests/test_pod_meetings_polish_1934.py::"
        "test_student_who_cant_make_meeting_2_gets_an_offer_in_the_same_week",
        "playwright_tests/test_pod_meetings_polish_1934.py::"
        "test_no_nearby_time_fits_and_the_student_is_told_so",
        "playwright_tests/test_pod_meetings_polish_1934.py::"
        "test_pod_member_adds_then_changes_the_call_link_under_the_meetings_heading",
        "playwright_tests/test_pod_meetings_polish_1934.py::"
        "test_members_in_other_timezones_read_clock_changes_correctly",
        "playwright_tests/test_pod_meetings_polish_1934.py::"
        "test_staff_can_only_mark_a_meeting_held_after_it_starts",
    })

    issue_1920_owners = frozenset({
        "playwright_tests/test_pod_chat_1920.py::"
        "test_pod_member_introduces_themselves_in_an_empty_chat",
        "playwright_tests/test_pod_chat_1920.py::"
        "test_pod_mate_catches_up_on_new_messages_from_the_pods_tab",
        "playwright_tests/test_pod_chat_1920.py::"
        "test_member_replies_with_a_link_and_a_multi_line_message",
        "playwright_tests/test_pod_chat_1920.py::"
        "test_member_who_is_not_in_the_pod_cannot_read_or_post",
        "playwright_tests/test_pod_chat_1920.py::"
        "test_pod_that_moved_to_slack_still_lets_a_basic_member_chat",
        "playwright_tests/test_pod_chat_1920.py::"
        "test_over_eager_member_hits_the_message_rate_limit",
        "playwright_tests/test_pod_chat_1920.py::"
        "test_member_tries_to_send_an_empty_or_too_long_message",
        "playwright_tests/test_pod_chat_1920.py::"
        "test_staff_moderator_hides_an_off_topic_message",
        "playwright_tests/test_pod_chat_1920.py::"
        "test_staff_reads_a_pod_chat_from_the_member_page_without_posting",
        "playwright_tests/test_pod_chat_1920.py::"
        "test_operator_switches_chat_off_for_the_pilot",
    })

    issue_1928_owners = frozenset({
        "playwright_tests/test_pod_overlap_nudge_1928.py::"
        "test_member_uses_the_weekly_overlap_to_spot_an_evening_across_timezones",
        "playwright_tests/test_pod_overlap_nudge_1928.py::"
        "test_overlap_is_honest_when_a_member_has_no_availability",
        "playwright_tests/test_pod_overlap_nudge_1928.py::"
        "test_pod_of_one_has_no_overlap_accordion",
        "playwright_tests/test_pod_overlap_nudge_1928.py::"
        "test_cohort_member_browsing_another_pod_cannot_see_its_overlap",
        "playwright_tests/test_pod_overlap_nudge_1928.py::"
        "test_phone_user_keeps_the_simple_suggested_times_list",
        "playwright_tests/test_pod_overlap_nudge_1928.py::"
        "test_member_is_prompted_to_plan_the_first_meeting_and_the_prompt_clears",
        "playwright_tests/test_pod_overlap_nudge_1928.py::"
        "test_pod_that_moved_to_slack_is_not_nagged",
        "playwright_tests/test_pod_overlap_nudge_1928.py::"
        "test_freshly_matched_pod_waits_until_staff_lowers_the_threshold",
        "playwright_tests/test_pod_overlap_nudge_1928.py::"
        "test_pod_whose_only_proposal_expired_is_nudged_again",
        "playwright_tests/test_pod_overlap_nudge_1928.py::"
        "test_member_with_nothing_else_this_week_still_sees_the_nudge",
    })

    issue_1935_owners = frozenset({
        "playwright_tests/test_pod_stuck_proposals_1935.py::"
        "test_staff_spots_a_stuck_proposal_and_sees_who_has_not_answered",
        "playwright_tests/test_pod_stuck_proposals_1935.py::"
        "test_proposal_stops_being_stuck_once_the_quiet_member_answers",
        "playwright_tests/test_pod_stuck_proposals_1935.py::"
        "test_operator_lowers_the_stuck_threshold_in_studio_settings",
        "playwright_tests/test_pod_stuck_proposals_1935.py::"
        "test_a_moved_proposal_is_no_longer_stuck",
    })

    issue_1896_owners = frozenset({
        "playwright_tests/test_homework_answer_guideline_1896.py::"
        "test_homework_learner_sees_guideline_only_while_typing_and_can_still_post",
        "playwright_tests/test_homework_answer_guideline_1896.py::"
        "test_stepper_and_all_questions_homework_both_show_the_guideline",
        "playwright_tests/test_homework_answer_guideline_1896.py::"
        "test_lesson_learner_is_not_shown_the_homework_guideline",
    })

    issue_1944_owners = frozenset({
        "playwright_tests/test_studio_homework_presentation_1944.py::"
        "test_staff_walks_free_text_answers_one_by_one",
        "playwright_tests/test_studio_homework_presentation_1944.py::"
        "test_presentation_keeps_learner_emails_blurred",
        "playwright_tests/test_studio_homework_presentation_1944.py::"
        "test_talked_about_persists_and_skips_the_marked_answer",
        "playwright_tests/test_studio_homework_presentation_1944.py::"
        "test_accordion_can_unmark_talked_about",
        "playwright_tests/test_studio_homework_presentation_1944.py::"
        "test_new_submission_appears_without_reload_and_keeps_current_item",
        "playwright_tests/test_studio_homework_presentation_1944.py::"
        "test_markdown_renders_in_studio_accordion_and_presentation",
        "playwright_tests/test_studio_homework_presentation_1944.py::"
        "test_member_review_preview_renders_markdown",
        "playwright_tests/test_studio_homework_presentation_1944.py::"
        "test_multiple_choice_homework_shows_empty_presentation",
        "playwright_tests/test_studio_homework_presentation_1944.py::"
        "test_talked_marks_are_per_homework",
        "playwright_tests/test_studio_homework_presentation_1944.py::"
        "test_empty_submissions_wait_for_the_first_free_text",
    })

    issue_1922_owners = frozenset({
        "playwright_tests/test_pod_artifacts_1922.py::"
        "test_member_sees_the_recording_tip_before_the_pods_next_meeting",
        "playwright_tests/test_pod_artifacts_1922.py::"
        "test_member_pastes_notes_after_a_meeting_and_the_meeting_counts_as_held",
        "playwright_tests/test_pod_artifacts_1922.py::"
        "test_member_uploads_a_zoom_transcript_file",
        "playwright_tests/test_pod_artifacts_1922.py::"
        "test_member_gets_clear_help_when_the_upload_is_wrong",
        "playwright_tests/test_pod_artifacts_1922.py::"
        "test_podmate_reads_the_notes_another_member_added",
        "playwright_tests/test_pod_artifacts_1922.py::"
        "test_member_removes_notes_they_shared_by_mistake",
        "playwright_tests/test_pod_artifacts_1922.py::"
        "test_someone_outside_the_pod_cannot_read_its_notes",
        "playwright_tests/test_pod_artifacts_1922.py::"
        "test_staff_review_a_pods_transcripts_in_studio",
        "playwright_tests/test_pod_artifacts_1922.py::"
        "test_pods_without_the_notes_feature_keep_the_plain_held_flow",
    })

    issue_1942_owners = frozenset({
        "playwright_tests/test_course_announcements_1942.py::"
        "test_enrolled_learner_reads_a_new_course_announcement",
        "playwright_tests/test_course_announcements_1942.py::"
        "test_enrolled_learner_finds_empty_announcements_tab",
        "playwright_tests/test_course_announcements_1942.py::"
        "test_instructor_publishes_from_studio_and_learner_sees_it",
        "playwright_tests/test_course_announcements_1942.py::"
        "test_non_enrolled_member_cannot_find_course_announcements",
        "playwright_tests/test_course_announcements_1942.py::"
        "test_anonymous_visitor_is_asked_to_sign_in",
        "playwright_tests/test_course_announcements_1942.py::"
        "test_staff_previews_announcements_without_enrolling",
        "playwright_tests/test_course_announcements_1942.py::"
        "test_learner_sees_newest_announcement_first",
        "playwright_tests/test_course_announcements_1942.py::"
        "test_instructor_edits_published_announcement_without_reemail_confirm",
    })

    issue_1937_owners = frozenset({
        "playwright_tests/test_pod_unconfirmable_1937.py::"
        "test_pod_learns_a_proposed_time_is_dead_and_moves_on_with_the_next_best_time",
        "playwright_tests/test_pod_unconfirmable_1937.py::"
        "test_proposer_is_told_by_the_bell_that_their_time_cant_be_confirmed",
        "playwright_tests/test_pod_unconfirmable_1937.py::"
        "test_member_proposes_another_time_when_no_next_best_time_exists",
        "playwright_tests/test_pod_unconfirmable_1937.py::"
        "test_member_changes_their_mind_and_the_proposal_is_back_on_track",
        "playwright_tests/test_pod_unconfirmable_1937.py::"
        "test_one_absence_in_a_larger_pod_does_not_raise_a_false_alarm",
        "playwright_tests/test_pod_unconfirmable_1937.py::"
        "test_member_checking_their_week_is_not_nagged_about_a_dead_proposal",
        "playwright_tests/test_pod_unconfirmable_1937.py::"
        "test_student_cancels_a_proposal_and_a_confirmed_meeting_with_the_same_wording",
        "playwright_tests/test_pod_unconfirmable_1937.py::"
        "test_member_finds_the_call_link_once_not_twice",
        "playwright_tests/test_pod_unconfirmable_1937.py::"
        "test_member_sees_how_fresh_a_proposal_is_in_their_own_words",
    })

    issue_1940_owners = frozenset({
        "playwright_tests/test_pod_unconfirmable_followup_1940.py::"
        "test_student_with_a_dead_proposal_is_pointed_back_to_the_meeting",
        "playwright_tests/test_pod_unconfirmable_followup_1940.py::"
        "test_student_with_a_live_proposal_still_sees_the_confirm_or_cancel_rule",
        "playwright_tests/test_pod_unconfirmable_followup_1940.py::"
        "test_student_replaces_a_dead_proposal_and_sees_what_happened_to_the_old_one",
        "playwright_tests/test_pod_unconfirmable_followup_1940.py::"
        "test_student_who_cancels_by_hand_sees_a_plain_cancelled_row",
        "playwright_tests/test_pod_unconfirmable_followup_1940.py::"
        "test_student_reads_a_moved_dead_proposal_top_to_bottom",
        "playwright_tests/test_pod_unconfirmable_followup_1940.py::"
        "test_student_reads_a_moved_proposal_still_waiting_on_answers",
    })

    issue_1948_owners = frozenset({
        "playwright_tests/test_public_booking_1948.py::"
        "TestPublicBookingFlow::test_request_a_call_links_to_new_booking",
        "playwright_tests/test_public_booking_1948.py::"
        "TestPublicBookingFlow::test_public_booking_and_management",
    })

    issue_1953_owners = frozenset({
        "playwright_tests/test_booking_one_call_1953.py::"
        "TestBookingOneCall1953::test_01_anonymous_access_redirects_to_login",
        "playwright_tests/test_booking_one_call_1953.py::"
        "TestBookingOneCall1953::test_02_non_onboarded_member_sees_onboarding_gate",
        "playwright_tests/test_booking_one_call_1953.py::"
        "TestBookingOneCall1953::test_03_onboarded_member_sees_calendar",
        "playwright_tests/test_booking_one_call_1953.py::"
        "TestBookingOneCall1953::test_04_member_completes_booking_and_allowance_consumed",
        "playwright_tests/test_booking_one_call_1953.py::"
        "TestBookingOneCall1953::test_05_member_with_active_booking_sees_banner_and_gated",
        "playwright_tests/test_booking_one_call_1953.py::"
        "TestBookingOneCall1953::test_06_member_reschedules_active_booking",
        "playwright_tests/test_booking_one_call_1953.py::"
        "TestBookingOneCall1953::test_07_member_cancels_active_booking_and_allowance_restores",
        "playwright_tests/test_booking_one_call_1953.py::"
        "TestBookingOneCall1953::test_08_member_with_zero_allowance_sees_request_form",
        "playwright_tests/test_booking_one_call_1953.py::"
        "TestBookingOneCall1953::test_09_member_submits_call_request_and_sees_pending_banner",
        "playwright_tests/test_booking_one_call_1953.py::"
        "TestBookingOneCall1953::test_10_staff_reviews_and_approves_call_request_in_studio",
    })

    mentorship_owners = frozenset({
        "playwright_tests/test_membership_tiers.py::"
        "TestScenario9CumulativeFeatureLists::test_mentorship_tier_features",
        "playwright_tests/test_membership_tiers.py::"
        "TestScenario11ProjectMentorship::test_cap_reached_shows_full_disabled_state",
        "playwright_tests/test_membership_tiers.py::"
        "TestScenario11ProjectMentorship::test_mentorship_member_sees_review_email_cta_on_account",
    })

    issue_2188_owners = frozenset({
        "playwright_tests/test_aihero_qualification_2188.py::test_aihero_project_request_reaches_staff_queue",
        "playwright_tests/test_aihero_qualification_2188.py::test_aihero_learner_can_skip_the_call",
        "playwright_tests/test_aihero_qualification_2188.py::test_aihero_preserves_answers_when_required_payer_is_missing",
    })

    issue_2177_owners = frozenset({
        "playwright_tests/test_about_team_2177.py::test_header_team_link_lands_on_the_current_team",
        "playwright_tests/test_about_team_2177.py::test_vancesca_card_displays_loaded_photo",
        "playwright_tests/test_about_team_2177.py::test_former_cofounder_is_listed_as_no_longer_active",
        "playwright_tests/test_about_team_2177.py::test_linkedin_links_open_in_a_new_tab",
        "playwright_tests/test_about_team_2177.py::test_reader_continues_from_team_to_membership",
        "playwright_tests/test_about_team_2177.py::test_mobile_menu_reaches_team_section",
        "playwright_tests/test_static_page_design_1229.py::"
        "test_about_keeps_team_and_safe_linkedin_handoff",
    })

    booking_month_end_owners = frozenset({
        "playwright_tests/test_booking_month_end_auto_advance.py::"
        "TestBookingCalendarSkipsEmptyMonths::"
        "test_booking_page_lands_on_next_month_with_availability",
        "playwright_tests/test_booking_month_end_auto_advance.py::"
        "TestBookingCalendarSkipsEmptyMonths::"
        "test_reschedule_page_lands_on_next_month_with_availability",
    })

    issue_1959_owners = frozenset({
        "playwright_tests/test_perf_pollers.py::"
        "test_notification_poll_stops_after_auth_failure",
        "playwright_tests/test_perf_pollers.py::"
        "test_worker_poll_never_overlaps_a_slow_response",
        "playwright_tests/test_perf_pollers.py::"
        "test_sync_poll_backs_off_and_stops_when_sync_finishes",
        "playwright_tests/test_perf_pollers.py::"
        "test_import_poll_pauses_hidden_and_stops_when_finished",
    })

    issue_1962_owners = frozenset({
        "playwright_tests/test_perf_pollers.py::"
        "test_homework_poll_pauses_never_overlaps_and_recovers_with_backoff",
    })

    issue_1938_owners = frozenset({
        "playwright_tests/test_pod_stuck_alert_followup_1938.py::"
        "test_staff_sees_a_pod_waiting_on_a_proposal_not_idle",
        "playwright_tests/test_pod_stuck_alert_followup_1938.py::"
        "test_staff_spots_a_short_notice_proposal_before_it_expires",
        "playwright_tests/test_pod_stuck_alert_followup_1938.py::"
        "test_a_far_ahead_proposal_is_not_flagged_too_early",
        "playwright_tests/test_pod_stuck_alert_followup_1938.py::"
        "test_staff_sees_a_proposal_that_can_no_longer_be_confirmed",
        "playwright_tests/test_pod_stuck_alert_followup_1938.py::"
        "test_the_unconfirmable_label_clears_once_the_pod_recovers",
        "playwright_tests/test_pod_stuck_alert_followup_1938.py::"
        "test_staff_sees_two_open_proposals_counted_once_per_series",
        "playwright_tests/test_pod_stuck_alert_followup_1938.py::"
        "test_a_pod_with_a_confirmed_meeting_still_shows_its_next_meeting",
    })

    issue_1921_owners = frozenset({
        "playwright_tests/test_sprint_pods_1921.py::"
        "test_enrolled_member_finds_pods_on_the_sprint_page_and_starts_one",
        "playwright_tests/test_sprint_pods_1921.py::"
        "test_pod_members_agree_a_meeting_time_on_a_sprint_pod",
        "playwright_tests/test_sprint_pods_1921.py::"
        "test_pod_members_chat_on_a_sprint_pod",
        "playwright_tests/test_sprint_pods_1921.py::"
        "test_member_who_leaves_the_sprint_is_removed_from_its_pods",
        "playwright_tests/test_sprint_pods_1921.py::"
        "test_visitor_who_is_not_in_the_sprint_cannot_see_its_pods",
        "playwright_tests/test_sprint_pods_1921.py::"
        "test_sprint_with_pods_turned_off_shows_nothing",
        "playwright_tests/test_sprint_pods_1921.py::"
        "test_member_enrolled_below_the_sprint_tier_uses_pods_but_not_slack",
        "playwright_tests/test_sprint_pods_1921.py::"
        "test_staff_turn_on_pods_for_a_sprint_and_prepare_a_pod_in_studio",
        "playwright_tests/test_sprint_pods_1921.py::"
        "test_cohort_pods_keep_working_unchanged",
    })

    issue_1827_owners = frozenset({
        "playwright_tests/test_homework_step_paths_1827.py::"
        "test_first_time_learner_starts_homework_at_a_clean_path_url",
        "playwright_tests/test_homework_step_paths_1827.py::"
        "test_returning_learner_resumes_the_existing_draft",
        "playwright_tests/test_homework_step_paths_1827.py::"
        "test_learner_moves_between_path_steps_without_losing_an_answer",
        "playwright_tests/test_homework_step_paths_1827.py::"
        "test_cohort_learner_keeps_cohort_context_across_every_step",
        "playwright_tests/test_homework_step_paths_1827.py::"
        "test_learner_submits_and_updates_at_the_review_path",
        "playwright_tests/test_homework_step_paths_1827.py::"
        "test_learner_follows_a_previously_copied_query_url",
        "playwright_tests/test_homework_step_paths_1827.py::"
        "test_learner_recovers_after_an_authored_question_changes",
        "playwright_tests/test_homework_step_paths_1827.py::"
        "test_path_dispatch_does_not_steal_another_course_route",
    })

    issue_1828_owners = frozenset({
        "playwright_tests/test_homework_learning_public.py::"
        "test_examples_open_by_keyboard_and_links_survive_refresh_edit_and_review",
        "playwright_tests/test_homework_learning_public.py::"
        "test_invalid_public_link_shows_targeted_error_and_keeps_the_draft",
    })

    issue_1984_owners = frozenset({
        "playwright_tests/test_study_groups_1984.py::"
        "test_cohort_participant_joins_two_groups_for_broader_peer_support",
        "playwright_tests/test_study_groups_1984.py::"
        "test_sprint_participant_joins_without_an_approval_queue",
        "playwright_tests/test_study_groups_1984.py::"
        "test_member_leaves_one_group_while_keeping_another",
        "playwright_tests/test_study_groups_1984.py::"
        "test_participant_understands_a_closed_groups_boundary",
        "playwright_tests/test_study_groups_1984.py::"
        "test_ineligible_viewer_cannot_mutate_membership",
        "playwright_tests/test_study_groups_responsive_1984.py::"
        "test_learner_scans_a_long_group_list_efficiently",
        "playwright_tests/test_study_groups_responsive_1984.py::"
        "test_member_acts_from_a_narrow_screen_group_list_in_light_and_dark",
        "playwright_tests/test_study_groups_1984.py::"
        "test_participant_distinguishes_a_meeting_plan_from_a_scheduled_meeting",
        "playwright_tests/test_study_groups_1984.py::"
        "test_staff_publishes_copy_without_exposing_formation_history",
        "playwright_tests/test_study_groups_1984.py::"
        "test_imported_groups_survive_the_transition_intact",
    })

    issue_1980_owners = frozenset({
        "playwright_tests/test_self_paced_progress_1980.py::test_self_paced_learner_starts_with_real_material",
        "playwright_tests/test_self_paced_progress_1980.py::test_self_paced_learner_finishes_without_empty_session",
        "playwright_tests/test_self_paced_progress_1980.py::test_current_dated_learner_keeps_live_session_journey",
        "playwright_tests/test_self_paced_progress_1980.py::test_returning_alumnus_follows_new_self_paced_path",
        "playwright_tests/test_self_paced_progress_1980.py::test_authenticated_progress_api_matches_default_cohort",
    })

    youtube_referrer_owners = frozenset({
        "playwright_tests/test_video_player.py::"
        "TestYouTubeCourseUnitSendsReferrer::"
        "test_youtube_embed_request_sends_page_origin",
    })

    issue_1837_owners = frozenset({
        "playwright_tests/test_studio_open_1837.py::"
        "test_staff_opens_studio_from_a_workshop",
        "playwright_tests/test_studio_open_1837.py::"
        "test_anonymous_course_pages_hide_the_studio_control",
        "playwright_tests/test_studio_open_1837.py::"
        "test_staff_reviews_homework_submissions_from_the_course",
        "playwright_tests/test_studio_open_1837.py::"
        "test_staff_opens_the_section_studio_destinations",
        "playwright_tests/test_studio_open_1837.py::"
        "test_staff_opens_the_enrolled_homework_or_the_unit_editor",
        "playwright_tests/test_studio_open_1837.py::"
        "test_staff_reviews_homeworks_in_module_order_for_one_cohort",
        "playwright_tests/test_studio_open_1837.py::"
        "test_staff_hides_learner_emails_across_submissions_pages",
    })

    reader_mobile_polish_owners = frozenset({
        "playwright_tests/test_reader_mobile_drawer_bar.py::"
        "test_workshop_drawer_opens_as_overlay_and_closes_on_backdrop_tap",
        "playwright_tests/test_reader_mobile_drawer_bar.py::"
        "test_sticky_bottom_nav_visible_mid_lesson",
        "playwright_tests/test_reader_mobile_drawer_bar.py::"
        "test_first_visit_consent_panel_keeps_sticky_bar_reachable",
        "playwright_tests/test_studio_edit_button.py::"
        "TestStudioEditButtonOnEventDetail::"
        "test_staff_on_phone_opens_studio_from_the_header_menu",
    })

    cohort_series_owners = frozenset({
        "playwright_tests/test_studio_cohort_series.py::"
        "test_staff_links_an_unlinked_cohort_to_its_series",
    })

    video_chapter_owners = frozenset({
        "playwright_tests/test_video_player_chapters.py::"
        "test_main_member_uses_keyboard_chapters_and_tracks_self_hosted_playback",
        "playwright_tests/test_video_player_chapters.py::"
        "test_youtube_playback_updates_the_active_chapter",
    })

    design_layout_guard_owners = frozenset({
        "playwright_tests/test_design_layout_guard.py::"
        "test_course_home_tabs_keep_actions_below_their_headings",
        "playwright_tests/test_design_layout_guard.py::"
        "test_course_reader_pages_keep_actions_below_their_headings",
        "playwright_tests/test_design_layout_guard.py::"
        "test_workshop_and_dashboard_keep_actions_below_their_headings",
        "playwright_tests/test_design_layout_guard.py::"
        "test_activation_checklists_share_one_action_placement",
    })

    workshop_search_owners = frozenset({
        "playwright_tests/test_workshop_search.py::"
        "test_workshop_catalog_search_suggests_workshops_and_pages",
        "playwright_tests/test_workshop_search.py::"
        "test_course_home_search_suggests_unit_and_keeps_cohort",
    })

    checklist_skip_owners = frozenset({
        "playwright_tests/test_course_home_1783.py::"
        "test_course_home_checklist_skip_updates_in_place",
    })

    self_paced_home_owners = frozenset({
        "playwright_tests/test_course_home_1783.py::"
        "test_self_paced_learner_sees_work_without_sessions_or_dates",
    })

    studio_sidebar_rail_owners = frozenset({
        "playwright_tests/test_studio_sidebar_rail.py::"
        "test_collapse_persists_and_expand_restores_labels",
        "playwright_tests/test_studio_sidebar_rail.py::"
        "test_mobile_drawer_ignores_collapsed_preference",
    })

    hotfix_cohort_owners = frozenset({
        "playwright_tests/test_studio_enrollment_cohort.py::"
        "test_staff_picks_and_changes_a_users_cohort",
    })

    issue_1916_owners = frozenset({
        "playwright_tests/test_homework_rows_1916.py::"
        "test_learner_status_follows_homework_progress_across_the_course",
        "playwright_tests/test_homework_rows_1916.py::"
        "test_learner_moves_between_homework_steps_from_the_sidebar",
        "playwright_tests/test_homework_rows_1916.py::"
        "test_past_due_homework_stays_open_until_the_operator_closes_it",
        "playwright_tests/test_homework_rows_1916.py::"
        "test_scored_and_unsubmitted_changes_follow_the_learner",
        "playwright_tests/test_homework_rows_1916.py::"
        "test_anonymous_and_staff_preview_see_count_without_status",
        "playwright_tests/test_homework_rows_1916.py::"
        "test_zero_question_homework_and_no_cohort_render_clean_rows",
        "playwright_tests/test_homework_rows_1916.py::"
        "test_phone_learner_reads_long_status_without_overflow",
    })

    tag_crawl_safety_owners = frozenset({
        "playwright_tests/test_member_empty_states_1227.py::"
        "test_visitor_gets_not_found_for_unmatched_tag_url",
    })

    def test_reviewed_recap_owner_stays_in_browser_partition(self):
        manifest = load_live_manifest()

        self.assertIn(self.recap_api_owner, manifest["LEGACY_DECLARED_BROWSER"])
        self.assertNotIn(self.recap_api_owner, manifest["LEGACY_NON_BROWSER"])
        self.assertIn(self.recap_api_owner, LEGACY_DECLARED_BROWSER_CEILING)
        self.assertNotIn(self.recap_api_owner, LEGACY_NON_BROWSER_CEILING)
        self.assertNotIn(self.bookclub_api_owner, manifest["LEGACY_NON_BROWSER"])
        self.assertNotIn(self.bookclub_api_owner, manifest["LEGACY_DECLARED_BROWSER"])
        self.assertIn(self.bookclub_api_owner, LEGACY_NON_BROWSER_CEILING)
        for owner in self.community_api_owners:
            self.assertNotIn(owner, manifest["LEGACY_NON_BROWSER"])
            self.assertNotIn(owner, manifest["LEGACY_DECLARED_BROWSER"])
            self.assertIn(owner, LEGACY_NON_BROWSER_CEILING)
        self.assertNotIn(self.slack_live_owner, manifest["LEGACY_NON_BROWSER"])
        self.assertNotIn(self.slack_live_owner, manifest["LEGACY_DECLARED_BROWSER"])
        self.assertIn(self.slack_live_owner, LEGACY_NON_BROWSER_CEILING)
        for owner in self.content_http_owners:
            self.assertNotIn(owner, manifest["LEGACY_NON_BROWSER"])
            self.assertNotIn(owner, manifest["LEGACY_DECLARED_BROWSER"])
            self.assertIn(owner, LEGACY_NON_BROWSER_CEILING)
        for owner in self.event_api_owners:
            self.assertNotIn(owner, manifest["LEGACY_NON_BROWSER"])
            self.assertNotIn(owner, manifest["LEGACY_DECLARED_BROWSER"])
            self.assertIn(owner, LEGACY_NON_BROWSER_CEILING)
        for owner in self.event_calendar_http_owners:
            self.assertNotIn(owner, manifest["LEGACY_NON_BROWSER"])
            self.assertNotIn(owner, manifest["LEGACY_DECLARED_BROWSER"])
            self.assertIn(owner, LEGACY_NON_BROWSER_CEILING)
        for owner in self.studio_auth_http_owners:
            self.assertNotIn(owner, manifest["LEGACY_NON_BROWSER"])
            self.assertNotIn(owner, manifest["LEGACY_DECLARED_BROWSER"])
            self.assertIn(owner, LEGACY_NON_BROWSER_CEILING)
        for owner in self.browser_lifecycle_owners:
            self.assertNotIn(owner, manifest["LEGACY_NON_BROWSER"])
            self.assertNotIn(owner, manifest["LEGACY_DECLARED_BROWSER"])
            self.assertIn(owner, LEGACY_NON_BROWSER_CEILING)
        self.assertEqual(len(WORKTREE_SESSION_GUARD_OWNER_IDS), 33)
        for owner in WORKTREE_SESSION_GUARD_OWNER_IDS:
            self.assertNotIn(owner, manifest["LEGACY_NON_BROWSER"])
            self.assertNotIn(owner, manifest["LEGACY_DECLARED_BROWSER"])
            self.assertIn(owner, LEGACY_NON_BROWSER_CEILING)
        self.assertEqual(len(REPOSITORY_STATIC_OWNER_IDS), 3)
        for owner in REPOSITORY_STATIC_OWNER_IDS:
            self.assertNotIn(owner, manifest["LEGACY_NON_BROWSER"])
            self.assertNotIn(owner, manifest["LEGACY_DECLARED_BROWSER"])
            self.assertIn(owner, LEGACY_NON_BROWSER_CEILING)
        self.assertEqual(len(DEV_GOTO_RESILIENCE_GUARD_OWNER_IDS), 2)
        for owner in DEV_GOTO_RESILIENCE_GUARD_OWNER_IDS:
            self.assertNotIn(owner, manifest["LEGACY_NON_BROWSER"])
            self.assertNotIn(owner, manifest["LEGACY_DECLARED_BROWSER"])
            self.assertIn(owner, LEGACY_NON_BROWSER_CEILING)
        self.assertEqual(len(DATE_ROT_GUARD_OWNER_IDS), 7)
        for owner in DATE_ROT_GUARD_OWNER_IDS:
            self.assertNotIn(owner, manifest["LEGACY_NON_BROWSER"])
            self.assertNotIn(owner, manifest["LEGACY_DECLARED_BROWSER"])
            self.assertIn(owner, LEGACY_NON_BROWSER_CEILING)
        self.assertEqual(len(PORT_RESOLUTION_POLICY_OWNER_IDS), 5)
        for owner in PORT_RESOLUTION_POLICY_OWNER_IDS:
            self.assertNotIn(owner, manifest["LEGACY_NON_BROWSER"])
            self.assertNotIn(owner, manifest["LEGACY_DECLARED_BROWSER"])
            self.assertIn(owner, LEGACY_NON_BROWSER_CEILING)
        self.assertEqual(len(manifest["LEGACY_DECLARED_BROWSER"]), 2234)
        self.assertEqual(len(manifest["LEGACY_NON_BROWSER"]), 0)
        self.assertEqual(len(LEGACY_DECLARED_BROWSER_CEILING), 2258)
        self.assertEqual(len(LEGACY_NON_BROWSER_CEILING), 81)

    def test_worktree_session_guard_owners_collect_in_native_suite(self):
        source = ROOT / "playwright_tests" / "test_worktree_session_guard.py"
        destination = "tests.test_worktree_session_guard"

        self.assertFalse(source.exists())
        self.assertEqual(
            defaultTestLoader.loadTestsFromName(destination).countTestCases(),
            33,
        )

    def test_repository_static_owners_collect_as_three_native_tests(self):
        self.assertEqual(len(REPOSITORY_STATIC_DESTINATIONS), 3)
        self.assertEqual(
            sum(
                defaultTestLoader.loadTestsFromName(destination).countTestCases()
                for destination in REPOSITORY_STATIC_DESTINATIONS
            ),
            3,
        )

    def test_dev_goto_resilience_owners_collect_as_six_native_tests(self):
        source = ROOT / "playwright_tests" / "test_dev_goto_resilience_guard.py"

        self.assertFalse(source.exists())
        self.assertEqual(
            defaultTestLoader.loadTestsFromName(
                DEV_GOTO_RESILIENCE_GUARD_DESTINATION
            ).countTestCases(),
            6,
        )

    def test_date_rot_guard_owners_collect_as_seven_native_tests(self):
        source = ROOT / "playwright_tests" / "test_date_rot_guard.py"

        self.assertFalse(source.exists())
        self.assertEqual(
            defaultTestLoader.loadTestsFromName(
                DATE_ROT_GUARD_DESTINATION
            ).countTestCases(),
            7,
        )

    def test_port_resolution_owners_collect_as_five_native_tests(self):
        source = ROOT / "playwright_tests" / "test_conftest_port_resolution.py"

        self.assertFalse(source.exists())
        self.assertEqual(
            defaultTestLoader.loadTestsFromName(
                PORT_RESOLUTION_POLICY_DESTINATION
            ).countTestCases(),
            5,
        )

    # Cohesion exception: this explicit union is the authoritative reviewed
    # inventory, and splitting it would obscure exact owner-set drift.
    def test_current_collection_exactly_matches_live_partition_without_runtime_startup(self):
        inventory = collect_inventory(extra_env={"PLAYWRIGHT_DJANGO_PORT": "65534"})
        errors = validate_inventory(
            set(inventory.owners),
            load_live_manifest(),
            declared_owners=inventory.declared_owners,
        )

        self.assertEqual(inventory.item_count, 2972)
        self.assertEqual(len(inventory.owners), 2767)
        self.assertEqual(
            inventory.declared_owners,
            {self.migrated_owner, self.campaign_owner, self.tag_cache_isolation_owner}
            | self.issue_1528_owners | self.issue_1529_owners
            | self.issue_1530_owners | self.issue_1531_owners
            | self.issue_1815_owners | self.issue_1837_owners
            | self.issue_1846_owners | self.issue_1897_owners
            | self.issue_1906_owners | self.issue_1894_owners
            | self.issue_1917_owners | self.issue_1923_owners
            | self.issue_1924_owners | self.issue_1925_owners
            | self.issue_1926_owners | self.issue_1795_owners
            | self.issue_1716_owners | self.issue_1918_owners
            | self.issue_1927_owners
            | self.issue_1929_owners
            | self.issue_1933_owners
            | self.issue_1936_owners
            | self.issue_1919_owners
            | self.issue_1934_owners
            | self.issue_1920_owners
            | self.issue_1935_owners
            | self.issue_1937_owners
            | self.issue_1922_owners
            | self.issue_1942_owners
            | self.issue_1944_owners
            | self.issue_1896_owners
            | self.issue_1928_owners
            | self.issue_1940_owners
            | self.issue_1948_owners
            | self.issue_1953_owners
            | self.mentorship_owners
            | self.issue_2177_owners
            | self.issue_2188_owners
            | self.booking_month_end_owners
            | self.issue_1959_owners
            | self.issue_1962_owners
            | self.issue_1949_owners
            | self.issue_1938_owners
            | self.issue_1921_owners
            | self.issue_1827_owners
            | self.issue_1828_owners
            | self.issue_1984_owners
            | self.issue_1980_owners
            | self.youtube_referrer_owners
            | self.reader_mobile_polish_owners
            | self.cohort_series_owners
            | self.video_chapter_owners
            | self.hotfix_cohort_owners
            | self.issue_1916_owners
            | self.design_layout_guard_owners
            | self.workshop_search_owners
            | self.checklist_skip_owners
            | self.self_paced_home_owners
            | self.studio_sidebar_rail_owners
            | self.ses_1552_owners
            | self.issue_1551_owners
            | self.issue_1557_owners
            | self.issue_1506_owners
            | self.issue_1515_owners
            | self.issue_1516_owners
            | self.issue_1565_owners
            | self.issue_1566_owners
            | self.issue_1567_owners
            | self.issue_1568_owners
            | self.issue_1572_owners
            | self.issue_1540_owners
            | self.issue_1541_owners
            | self.issue_1589_owners
            | self.issue_1591_owners
            | self.issue_2009_owners
            | self.issue_1590_owners
            | self.issue_1593_owners
            | self.issue_1594_owners
            | self.issue_1592_owners
            | self.issue_1597_owners
            | self.issue_1539_owners
            | self.issue_1542_owners
            | self.issue_1544_owners
            | self.issue_1556_owners
            | self.issue_1677_owners
            | self.issue_1688_owners
            | self.issue_1720_owners
            | self.issue_1719_owners
            | self.issue_1724_owners
            | self.issue_1725_owners
            | self.issue_1732_owners
            | self.issue_1736_owners
            | self.issue_1737_owners
            | self.issue_1745_owners
            | self.issue_1770_owners
            | self.issue_1777_owners
            | self.issue_1696_owners
            | self.onboarding_edit_answers_owners
            | self.issue_1778_owners
            | self.issue_1781_owners
            | self.issue_1782_owners
            | self.issue_1802_owners
            | self.issue_1833_owners
            | self.session_join_window_owners
            | self.template_comment_guard_owners
            | self.tag_crawl_safety_owners
            | self.device_login_owners,
        )
        self.assertNotIn(
            self.migrated_owner,
            load_live_manifest()["LEGACY_DECLARED_BROWSER"],
        )
        self.assertIn(self.migrated_owner, LEGACY_DECLARED_BROWSER_CEILING)
        self.assertNotIn(
            self.campaign_owner,
            load_live_manifest()["LEGACY_DECLARED_BROWSER"],
        )
        self.assertNotIn(self.campaign_owner, LEGACY_DECLARED_BROWSER_CEILING)
        for owner in (
            self.issue_1506_owners
            | self.issue_1515_owners
            | self.issue_1516_owners
            | self.issue_1565_owners
            | self.issue_1566_owners
            | self.issue_1528_owners
            | self.issue_1529_owners
            | self.issue_1530_owners
            | self.issue_1531_owners
            | self.issue_1589_owners
            | self.issue_1591_owners
            | self.issue_2009_owners
            | self.issue_1590_owners
            | self.issue_1593_owners
            | self.issue_1594_owners
            | self.issue_1592_owners
            | self.issue_1597_owners
            | self.issue_1542_owners
            | self.issue_1544_owners
            | self.issue_1556_owners
            | self.issue_1567_owners
            | self.issue_1568_owners
            | self.issue_1572_owners
            | self.issue_1677_owners
            | self.issue_1720_owners
            | self.issue_1724_owners
            | self.issue_1725_owners
            | self.issue_1736_owners
            | self.issue_1737_owners
            | self.issue_1745_owners
            | self.issue_1770_owners
            | self.issue_1777_owners
            | self.issue_1696_owners
            | self.onboarding_edit_answers_owners
            | self.issue_1778_owners
            | self.issue_1781_owners
            | self.issue_1782_owners
            | self.issue_1802_owners
            | self.issue_1944_owners
            | self.issue_1827_owners
            | self.issue_1828_owners
            | self.issue_1896_owners
            | self.issue_1948_owners
            | self.issue_1949_owners
            | self.issue_1959_owners
            | self.session_join_window_owners
            | self.template_comment_guard_owners
            | self.tag_crawl_safety_owners
            | self.issue_1980_owners
            | self.device_login_owners
            | {self.tag_cache_isolation_owner}
        ):
            self.assertNotIn(owner, load_live_manifest()["LEGACY_DECLARED_BROWSER"])
            self.assertNotIn(owner, LEGACY_DECLARED_BROWSER_CEILING)
        self.assertEqual(errors, [])
