// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

use libparsec::{LocalDevice, TmpPath, tmp_path};
use parsec_cli::ui::Ui;

use crate::{
    bootstrap_cli_test, test_ui,
    testenv_utils::{DEFAULT_ADMINISTRATION_TOKEN, TESTBED_SERVER},
};

#[rstest::rstest]
#[case::by_uid(|device: &LocalDevice| format!("--user-id={}", device.user_id.hex()))]
#[case::by_email(|device: &LocalDevice| format!("--user-email={}", device.human_handle.email()))]
#[tokio::test]
async fn totp_reset_by_email(
    tmp_path: TmpPath,
    test_ui: &Ui,
    #[case] get_user_id: impl FnOnce(&LocalDevice) -> String,
    #[values(true, false)] send_email: bool,
) {
    let (parsec_url, devices, org_id) = bootstrap_cli_test(test_ui, &tmp_path).await.unwrap();

    let mut cmd = assert_cmd::cargo::cargo_bin_cmd!("parsec-cli");
    cmd.arg("user");
    cmd.arg("totp-reset");
    cmd.arg("--addr");
    cmd.arg(parsec_url.to_string());
    cmd.arg("--token");
    cmd.arg(DEFAULT_ADMINISTRATION_TOKEN);
    cmd.arg("--organization");
    cmd.arg(org_id.as_ref());
    cmd.arg(get_user_id(&devices.alice));
    if send_email {
        cmd.arg("--send-email");
    }
    let assert_cmd = cmd.assert().success().stdout(
        predicates::str::is_match(format!(
            "^TOTP reset URL for user {uid} is http://.*/redirect/{org_id}\\?.*a=totp_reset&p=.*\n$",
            uid = devices.alice.user_id.hex(),
        ))
        .unwrap(),
    );
    if send_email {
        assert_cmd.stderr(predicates::str::contains(format!(
            "An email with the reset URL has been sent to {}\n",
            devices.alice.human_handle.email()
        )));
    }
}

#[rstest::rstest]
#[tokio::test]
async fn totp_reset_user_not_found(tmp_path: TmpPath, test_ui: &Ui) {
    let (_, _, org_id) = bootstrap_cli_test(test_ui, &tmp_path).await.unwrap();

    crate::assert_cmd_failure!(
        "user",
        "totp-reset",
        "--addr",
        &std::env::var(TESTBED_SERVER).unwrap(),
        "--token",
        DEFAULT_ADMINISTRATION_TOKEN,
        "--organization",
        org_id.as_ref(),
        "--user-email",
        "unknown@example.com"
    )
    .stderr(predicates::str::contains("User not found"));
}
