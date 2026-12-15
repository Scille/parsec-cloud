// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

use parsec_cli::ui::DataFormat;

#[rstest::rstest]
#[case::totp_reset(
    // cspell: disable-next-line
    "parsec3://localhost:6777/TestOrg-271317b7-c5fa-4853-b761-?no_ssl=true&a=totp_reset&p=ktgCoTiGL_PrShCfPx5h8majyMQQ_ARxoTRenMWUZJ6jvH4iVA",
    r"http://localhost:6777/redirect/TestOrg-271317b7-c5fa-4853-b761-\?a=totp_reset&p=ktgCoTiGL_PrShCfPx5h8majyMQQ_ARxoTRenMWUZJ6jvH4iVA"
)]
fn test_to_redirection_url(
    #[case] parsec3_url: &str,
    #[case] expected: &str,
    #[values(true, false)] json_format: bool,
) {
    let format = if json_format {
        DataFormat::Json
    } else {
        DataFormat::Plain
    };

    crate::assert_cmd_success!(
        "--format",
        format.to_string(),
        "to-redirection-url",
        parsec3_url
    )
    .stdout(
        match format {
            DataFormat::Plain => predicates::str::is_match(format!("^{expected}\n$")),
            DataFormat::Json => predicates::str::is_match(format!("^\"{expected}\"\n$")),
        }
        .unwrap(),
    );
}
