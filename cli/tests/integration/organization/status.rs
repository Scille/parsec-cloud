// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

use libparsec::{TmpPath, tmp_path};
use parsec_cli::ui::Ui;

use crate::{bootstrap_cli_test, test_ui, testenv_utils::DEFAULT_ADMINISTRATION_TOKEN};

#[rstest::rstest]
#[tokio::test]
async fn status_organization(tmp_path: TmpPath, test_ui: &Ui) {
    let (url, _, org_id) = bootstrap_cli_test(test_ui, &tmp_path).await.unwrap();

    let expect = format!(
        "{:#}",
        serde_json::json!({
            "active_users_limit": null,
            "is_bootstrapped": true,
            "is_expired": false,
            "expired_on": null,
            "realm_minimum_archiving_period_before_deletion": 2592000,
            "user_profile_outsider_allowed": true,
            "tos": null
        })
    );

    crate::assert_cmd_success!(
        "organization",
        "status",
        "--organization",
        org_id.as_ref(),
        "--addr",
        &url.to_string(),
        "--token",
        DEFAULT_ADMINISTRATION_TOKEN
    )
    .stdout(expect);
}
