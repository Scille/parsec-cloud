// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import { X509Certificate } from 'crypto';
import { Certificate, session } from 'electron';
import { readFile } from 'node:fs/promises';
import { isIP } from 'node:net';

export async function setupCustomCaFile(path: string | undefined) {
  if (path === undefined) {
    return; // nothing to do
  }

  let fileData: string;
  try {
    fileData = await readFile(path, 'utf8');
  } catch (e) {
    console.warn(`Failed to load custom ca file at '${path}', ignoring (${e})`);
    return;
  }

  const caCert = new X509Certificate(fileData);
  console.log(`Loaded custom CA with fingerprint ${caCert.fingerprint256}`);

  function isCurrentlyValid(cert: X509Certificate): boolean {
    const now = Date.now();
    return Date.parse(cert.validFrom) <= now && now <= Date.parse(cert.validTo);
  }

  function isIssuedBy(cert: X509Certificate, issuer: X509Certificate): boolean {
    // `checkIssued` only compares the metadata, `verify` checks the actual signature
    return cert.checkIssued(issuer) && cert.verify(issuer.publicKey);
  }

  function isTrustedChain(hostname: string, certificate: Certificate): boolean {
    try {
      let cert = new X509Certificate(certificate.data);
      let next: Certificate | undefined = certificate.issuerCert;

      const matchesHost = isIP(hostname) ? cert.checkIP(hostname) : cert.checkHost(hostname, { subject: 'never' });
      if (!matchesHost || !isCurrentlyValid(caCert)) {
        return false;
      }
      while (isCurrentlyValid(cert)) {
        if (isIssuedBy(cert, caCert)) {
          return true;
        }
        if (!next) {
          return false;
        }
        const issuer = new X509Certificate(next.data);
        // `ca` tells if the certificate is allowed to issue others (a regular server certificate is not)
        if (!issuer.ca || !isIssuedBy(cert, issuer)) {
          return false;
        }
        cert = issuer;
        // Only the next certificate in the list sent by the server, nothing guarantees that it actually issued the previous one.
        next = next.issuerCert;
      }
    } catch (e) {
      console.warn(`Failed to verify the certificate of '${hostname}' (${e})`);
    }
    return false;
  }

  // https://www.electronjs.org/docs/latest/api/session#sessetcertificateverifyprocproc
  session.defaultSession.setCertificateVerifyProc((request, callback) => {
    const cert = request.certificate;

    if (isTrustedChain(request.hostname, cert)) {
      callback(0); // Indicate success in certificate trust
    } else {
      callback(-3); // fallback to chromium verification result
    }
  });
}
