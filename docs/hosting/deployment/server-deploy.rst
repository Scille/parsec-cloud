.. Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

.. cspell:words conninfo literalinclude linenos

.. only:: fr

   |english-only|

.. _doc_hosting_deployment:

=================
Server Deployment
=================

This section describes how to deploy the **Parsec Server** on Linux.

Before you begin, take a look at the :ref:`Application architecture <doc_hosting_architecture>` section for an
overview of software systems and interactions involved with the Parsec Server.

The steps and requirements described in this section may vary based on your specific needs.
It is recommended to deploy and observe performance on a pilot project prior to using in production.

.. note::

  Some setup and administrative operations must be performed with **Parsec CLI** on Linux.
  Please refer to the :ref:`Install Parsec CLI on Linux <doc_cli_install_cli>` section.

Deployment options
==================

Parsec offers the following deployment options:

- :ref:`Container-Based deployment <doc_hosting_deployment_with_docker>`
- :ref:`Direct installation on Linux server <doc_hosting_deployment_with_linux>`

TL;DR - Quick deploy with Docker
================================

We provide a detailed explanation of the required configuration below.
But if you just want to deploy a Parsec server locally you can do it with the following commands:

.. code-block:: bash

   git clone --depth 1 --branch v3.11.1-a.0.dev.20804+f96926e https://github.com/Scille/parsec-cloud.git
   cd parsec-cloud/docs/hosting/deployment
   bash setup-tls.sh
   bash gen-secrets.sh
   docker compose --file parsec-server.docker.yaml up

.. _doc_hosting_deployment_prerequisites:

Prerequisites
=============

The Parsec Server depends on the following components:

- A `PostgreSQL`_ database to store Parsec metadata.
- An S3-like object storage (e.g. `OpenStack Swift`_ or `Amazon S3`_) to store encrypted data.
  See :ref:`S3 Object Storage Setup <doc_hosting_deployment_s3>` for configuration instructions.
- An `SMTP server`_ to allow sending emails from the Parsec Server.
- A `TSL/SSL server certificate`_ for ``HTTPS`` communication with Parsec client applications.

Optionally, the following components can be used to support additional features:

- A `Sentry Data Source Name (DSN)`_ to support Parsec Server telemetry reports.
- An `OpenBAO`_ server to support authentication with SSO.
- A dedicated sub-domain (e.g. ``editics.mydomain.com``) to support document editing from Parsec client applications.
  See :ref:`Editics Deployment <doc_hosting_deployment_editics>` for configuration instructions.

.. _PostgreSQL: https://www.postgresql.org/
.. _OpenStack Swift: https://docs.openstack.org/swift/latest/
.. _Amazon S3: https://aws.amazon.com/s3/
.. _SMTP server: https://en.wikipedia.org/wiki/Simple_Mail_Transfer_Protocol
.. _TSL/SSL server certificate: https://en.wikipedia.org/wiki/Public_key_certificate#TLS/SSL_server_certificate
.. _Sentry Data Source Name (DSN): https://docs.sentry.io/product/sentry-basics/concepts/dsn-explainer/
.. _OpenBao: https://github.com/openbao/openbao

.. important::

  For security reasons, installation and configuration of these components are not covered in this guide.
  Please refer to their corresponding official documentation for instructions on how to do it.

  This guide provides instructions for quickly settings up mock-ups or basic installs of those components.
  Keep in mind that these instructions are provided for convenience and **should not be used in production**.

.. important::

  It is not recommended to deploy both **Parsec Server** and **PostgreSQL database** on a single system for
  production use, but it is a good option for testing purposes.


.. _doc_hosting_deployment_system_requirements:

System Requirements
===================

The following panel describes the minimum software and hardware requirements.

.. admonition:: Minimum system requirements

  - **Hardware**: 1 vCPU/core with 1GB RAM
  - **Database**: PostgreSQL v16+, 20GB for metadata storage
  - **S3 Object Storage**: 2TB for encrypted data storage (around x100 metadata size)


Preparation
===========

.. _doc_hosting_deployment_tls_certificates:

TLS certificates
----------------

This section describe how to generate the required TLS certificates with a custom Certificate Authority (CA)
created for this purpose.

.. important::

  For a production environment, you should always use certificates issued from a trusted CA.

The ``setup-tls.sh`` script below will allow you to generate everything you need:

1. Generate the CA key & self-signed certificate (``tls/ca{-key}.pem``).
2. For ``parsec-s3`` and ``parsec-server`` services:

   a. Generate the service key & Certificate Signing Request (CSR) ``tls/$service{-key,}.pem``.
   b. Generate the certificate using the CSR and the CA.

.. admonition:: setup-tls.sh
   :collapsible: closed

   .. literalinclude:: setup-tls.sh
     :language: bash
     :linenos:


.. _doc_hosting_deployment_setup_env_files:

Set up the env files
--------------------

The easiest way to configure the Parsec Sever is by using environment variables.
These variables can be stored in a file and sourced before running the server.

In this guide, the environment variables are stored into multiple files in order to
better describe how to configure each component.

.. _creating_secrets:

Creating the secrets
^^^^^^^^^^^^^^^^^^^^

Deploying the services requires certain secret values:

- An administration token for admin operations on the server.
- A random seed for *parsec-account* (this is an unfinished feature, the seed is not being used but it is still required by the server)
- Access credential for ``rustfs``, which is the object-storage service used in the ``docker-compose`` stack.

For that, we provide a simple script that generate these secrets and save them locally:

.. admonition:: gen-secrets.sh
   :collapsible: closed

   .. literalinclude:: gen-secrets.sh
     :language: bash
     :linenos:

Database env file
^^^^^^^^^^^^^^^^^

Create the file ``parsec-db.env`` and specify the following content to configure the access to the PostgreSQL database:

.. admonition:: parsec-db.env
   :collapsible: open

   .. literalinclude:: parsec-db.env
     :language: bash
     :linenos:

SMTP env file
^^^^^^^^^^^^^

Create the file ``parsec-smtp.env`` to configure the access to the SMTP server (``mailhog`` in this case).

We need to set the connection information, the sender information, the default language the emails are sent in:

.. admonition:: parsec-smtp.env
   :collapsible: open

   .. literalinclude:: parsec-smtp.env
     :language: bash
     :linenos:

S3 env file
^^^^^^^^^^^

Create the file ``parsec-s3.env`` with the following content to set the URL for the S3-like service:

.. admonition:: parsec-s3.env
   :collapsible: open

   .. literalinclude:: parsec-s3.env
     :language: bash
     :linenos:

.. note::

   The env file re-use environment variables defined in ``rustfs.env`` and ``secrets/rustfs.env`` (cf: :ref:`Creating the secrets <creating_secrets>`).
   Those variables are used to configured the ``rustfs`` service that provide the object-storage API when using the ``docker-compose`` approach.

   .. admonition:: rustfs.env
    :collapsible: closed

    .. literalinclude:: rustfs.env
       :language: bash
       :linenos:



Parsec env file
^^^^^^^^^^^^^^^

Create the file ``parsec.env`` with the following content to configure the ``parsec-server`` service:

.. admonition:: parsec.env
   :collapsible: open

   .. literalinclude:: parsec.env
     :language: bash
     :linenos:

Parsec Server can be further configured with other environment variables.
To see the full list, run the following command and look for sections such as
``[env var: VARIABLE]`` next to each configuration option. For example:

.. code-block:: console

  $ python -m parsec run --help

  [...]

  --administration-token TOKEN    Secret token to access the Administration API
                                  [env var: PARSEC_ADMINISTRATION_TOKEN; required]

.. _doc_hosting_deployment_with_docker:

Deploy with Docker
==================

This section describes how to install Parsec Server with Docker on Linux.

This method is an alternative to the :ref:`Direct installation on Linux server <doc_hosting_deployment_with_linux>`.

Additional Requirements
-----------------------

In addition to the :ref:`base requirements <doc_hosting_deployment_prerequisites>`, you will need:

- `Docker Engine`_
- `Docker Compose`_ (plugin)

.. _Docker Engine: https://docs.docker.com/engine/
.. _Docker Compose: https://docs.docker.com/compose/

.. _doc_hosting_deployment_the_docker_compose_file:

The Docker Compose file
-----------------------

You can use the following Docker Compose file to deploy Parsec Server for testing:

.. admonition:: parsec-server.docker.yaml
   :collapsible: open

   .. literalinclude:: parsec-server.docker.yaml
     :language: yaml
     :linenos:

It will setup 4 services:

+--------------+-----------------------------------------------------------------------------------+
| Service name | Description                                                                       |
+==============+===================================================================================+
| ``postgres`` | The PostgreSQL database                                                           |
+--------------+-----------------------------------------------------------------------------------+
| ``s3``       | The Object Storage service                                                        |
+--------------+-----------------------------------------------------------------------------------+
| ``smtp``     | A mock SMTP server                                                                |
+--------------+-----------------------------------------------------------------------------------+
| ``parsec``   | The Parsec Server                                                                 |
+--------------+-----------------------------------------------------------------------------------+
| ``proxy``    | A Nginx proxy server, used as an example to configure a reverse proxy.            |
|              |                                                                                   |
|              | Learn more about                                                                  |
|              | :ref:`using Parsec behind a reverse proxy<doc_hosting_deployment_behind_a_proxy>` |
+--------------+-----------------------------------------------------------------------------------+

Starting the services
---------------------

The docker containers can be started as follows:

.. code-block:: bash

  docker compose -f parsec-server.docker.yaml up

Initial configuration
---------------------

When starting the ``docker-compose`` stack, it will also start some short-lived containers used to configure the different services (those short lived containers use the prefix `pre-`/`post-` in the configuration).

Setup S3 service
^^^^^^^^^^^^^^^^

One such service called ``post-s3``, execute the following script that automatically create a bucket for the server using the ``aws s3api`` CLI:

.. admonition:: init-s3.sh
   :collapsible: open


   .. literalinclude:: init-s3.sh
      :language: bash
      :linenos:

.. _doc_hosting_deployment_with_linux:

Deploy with Linux
=================

This section describes how to install Parsec Server directly on Linux.

This method is an alternative to the :ref:`Container-Based deployment <doc_hosting_deployment_with_docker>`.

Additional Requirements
-----------------------

In addition to the :ref:`base requirements <doc_hosting_deployment_prerequisites>`, you will need:

- Python v3.14 with ``pip`` and ``venv`` modules
- The `python requirements file`_ (``python-linux-requirements.txt``).

  .. version-changed:: 3.12.0

     ``python-linux-requirements.txt`` now includes ``parsec-cloud``, prior to that version you need to either patch the requirements file to include it or add ``parsec-cloud==<VERSION>`` to ``pip install``

- Parsec Server (Python package), available at https://pypi.org/project/parsec-cloud/

  - It can be installed with ``pip`` (see Installation step below).
  - To perform an offline install, you will need to download the package and all its dependencies.
    You can do this with `pip download`_.

.. _python requirements file: https://github.com/Scille/parsec-cloud/releases/download/v3.11.1-a.0.dev.20804+f96926e/python-linux-requirements.txt
.. _pip download: https://pip.pypa.io/en/stable/cli/pip_download/

Set up
------

Configure the env files as described in :ref:`Set up the env files <doc_hosting_deployment_setup_env_files>`.

Installation
------------

#. Set up a virtual env:

   .. code-block:: bash

     python -m venv venv

#. Activate the virtual env in your current shell:

   .. code-block:: bash

     source venv/bin/activate

#. Install Parsec Server:

   .. code-block:: bash

     python -m pip install \
       --require-virtualenv \
       --requirement python-linux-requirements.txt

#. Apply database migrations:

   .. code-block:: console

     $ set -a
     $ source parsec-db.env
     $ python -m parsec migrate


.. _doc_hosting_deployment_start_server:

Start the server
----------------

#. Create a wrapper script ``run-parsec-server`` with the following content:

   .. admonition:: run-parsec-server
      :collapsible: open

      .. code-block:: bash

        # Load the virtual env
        source venv/bin/activate

        # Load the env files into the environment table
        set -a
        source secrets/parsec-admin-token.env
        source parsec-db.env
        source parsec-smtp.env
        source parsec-s3.env
        source parsec.env
        set +a

        # Start Parsec Server
        python -m parsec run

#. Make the script executable

   .. code-block:: bash

     chmod +x run-parsec-server

#. Start Parsec Server with the wrapper:

   .. code-block:: bash

     ./run-parsec-server


.. _doc_hosting_deployment_behind_a_proxy:

Running behind a reverse proxy
==============================

To run Parsec behind a reverse proxy you will need to add the option ``--proxy-trusted-addresses`` or set the environment variable ``PARSEC_PROXY_TRUSTED_ADDRESSES`` to the address of the reverse proxy (e.g.: ``localhost``).

If this option is not set, the gunicorn/uvicorn ``FORWARDED_ALLOW_IPS`` environment variable is used, defaulting to trusting only localhost if absent.

.. tip::

  You can provide multiple addresses by separating them with a comma.
  For example: ``--proxy-trusted-addresses '::1,10.0.0.42'`` will trust the addresses ``::1`` and ``10.0.0.42``

An example of a reverse proxy configuration for ``nginx`` can be found in :ref:`the Docker Compose file <doc_hosting_deployment_the_docker_compose_file>`:

.. admonition:: parsec-server.docker.yaml
   :collapsible: open

   .. literalinclude:: parsec-server.docker.yaml
     :language: yaml
     :linenos:
     :lineno-match:
     :start-at: proxy
     :end-before: postgres

Use the following Nginx configuration file to serve the domain ``app.parsec.localhost`` by listening on port 80 and 443,
and proxy the requests to the Parsec Server.

.. admonition:: parsec-nginx.conf
   :collapsible: closed

   .. literalinclude:: parsec-nginx.conf
     :language: nginx
     :emphasize-lines: 14-16,22,24,52-58,63,70-76,81
     :linenos:

The important takeaways are:

- Set the ``X-Forwarded-For``, ``X-Forwarded-Proto`` and ``X-Forwarded-Port`` headers.

  - Currently, Parsec only uses the ``X-Forwarded-For`` and ``X-Forwarded-Proto`` headers,
    but it is better to set all of them to avoid any issue.

- Clear the ``Forwarded`` and ``X-Forwarded-Host`` headers.

  - Neither is used by Parsec, but they may be in the future: clearing them
    (i.e. passing them as empty to the Parsec Server) ensures a malicious request
    cannot forge their values.

- Forward the original ``Host`` header unchanged.

  - The Parsec Server relies on the ``Host`` header to know which domain the request
    is addressed to: in particular, it is used to only serve the
    :ref:`Editics <doc_hosting_deployment_editics>` pages on the editics domains.
  - Do not force the header to a fixed value: a deployment reachable from several
    domains (e.g. the main domain and the editics domains) would break, since all
    requests would appear as addressed to a single domain.

- Reject the requests whose ``Host`` header doesn't match any declared domain.

  - Since the ``Host`` header is attacker-controlled, it must not be blindly forwarded:
    here the catch-all ``server`` block (marked ``default_server``) rejects with a 400 error
    any request whose ``Host`` header doesn't match one of the declared ``server_name`` values,
    and ``ssl_reject_handshake`` does the same during the TLS handshake based on the SNI.
  - Hence the reverse proxy configuration must declare one ``server`` block per domain
    the Parsec Server is reachable from.


TLS Recommendation
==================

We recommend that connections to the service are made using a TLS layer.
If you are using a :ref:`reverse proxy<doc_hosting_deployment_behind_a_proxy>` refer to it's documentation on how to configure TLS:

- `Nginx SSL module configuration <https://nginx.org/en/docs/http/ngx_http_ssl_module.html>`_
- `Apache httpd SSL Howto <https://httpd.apache.org/docs/current/en/ssl/ssl_howto.html>`__
- `Traefik TLS configuration <https://doc.traefik.io/traefik/https/tls>`__

Or if you do not use a reverse proxy, see how to configure :ref:`TLS on the server <doc_hosting_deployment_tls_certificates>`.

.. _doc_hosting_deployment_server-tls-config:

TLS Server configuration
========================

We recommend that when user directly connects to the server (i.e. without using a :ref:`reverse proxy<doc_hosting_deployment_behind_a_proxy>`)
to configure the TLS settings on the server.

We provide 3 options to configure the TLS connection:

.. cspell: ignore Recommandations, sécurité

- ``--ssl-keyfile`` (``PARSEC_SSL_KEYFILE``): The TLS key file
- ``--ssl-certfile`` (``PARSEC_SSL_CERTFILE``): The TLS certificate file
- ``--ssl-ciphers`` (``PARSEC_SSL_CIPHERS``): A list of ciphers that can be used when the client & server negotiate which algorithm to use when doing the TLS handcheck

  .. note::

    You are not required to provide the ciphers list as we use a default list that was recommended by the
    `French Cybersecurity Agency (ANSSI) <https://cyber.gouv.fr/en>`__ in
    `Recommandations de sécurité relatives à TLS <doc_hosting_deployment_anssi_reco_tls_>`_

.. _doc_hosting_deployment_anssi_reco_tls: https://cyber.gouv.fr/sites/default/files/2017/07/anssi-guide-recommandations_de_securite_relatives_a_tls-v1.2.pdf

If you followed the installation described in `Deploy with Docker`_, you should only have to replace the file s
``tls/parsec.pem`` and ``tls/parsec-key.pem`` that where generated on section `TLS certificates`_.
The env variables ``PARSEC_SSL_KEYFILE`` and ``PARSEC_SSL_CERTFILE`` are already configured in ``parsec.env`` (see `Parsec env file`_).
