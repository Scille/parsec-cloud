.. Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

.. only:: fr

   |english-only|

.. _doc_hosting_deployment_editics:

==================
Editics Deployment
==================

Editics is the Parsec module supporting the **collaborative document editor** built into Parsec application.

Editing documents with Parsec built-in editor is convenient for users because it saves them
from having to download the document or open it with an external application.

Most important, it helps maintaining document confidentiality. External applications might
automatically synchronize user data in the cloud, even without opening the document.
Editics ensures the document never leaves Parsec perimeter.

This section explains how to set up Editics for your Parsec Server instance.

Security
========

If your Parsec Server enables the web application, Editics **must** be served from their own
sub-domain for security  reasons.

Web browsers isolate web pages by domain: pages served from the same domain can freely access each
other's content and data. The Editics built-in editor runs complex code and the document's content
may come from untrusted sources (e.g. a file shared by another user).

If Parsec and Editics shared the same domain, a malicious document exploiting a flaw in the editor could:

- take control of the Parsec application running in the same web browser tab, read the decrypted
  documents of all the user's workspaces and act on behalf of the user (share, modify or delete files...);
- access the data stored in the web browser by the Parsec web application.

With a dedicated sub-domain, the browser prevents Editics from accessing the Parsec application:
both can only exchange messages through a restricted channel (``postMessage``).

Requirements
============

- A dedicated sub-domain pointing to the Parsec Server.

  - For example, if Parsec server is hosted on ``mydomain.com``, you can use ``editics.mydomain.com`` sub-domain.

Configuration
=============

When running the Parsec Server, pass the Editics sub-domain to be used with ``--editics-server-addrs``
(or with the ``PARSEC_EDITICS_SERVER_ADDRS`` environment variable):

.. code-block:: bash

  PARSEC_SERVER_ADDR=parsec3://mydomain.com
  PARSEC_EDITICS_SERVER_ADDRS=parsec3://editics.mydomain.com

The Parsec Server will then:

- only serve Parsec application on ``mydomain.com``, and
- only serve Editics on ``editics.mydomain.com``

The application will retrieve the Editics domain from the server configuration.

.. _doc_hosting_deployment_editics_horizontal_scaling:

Horizontal scaling
------------------

Document editing sessions are hosted in memory by the Parsec Server instance that started them.

Editics can be scaled horizontally by running multiple Parsec Server instances, each one reachable
from its own dedicated Editics domain (``editics0.mydomain.com``, ``editics1.mydomain.com``, ...).

Since document editing sessions are sharded across instances, each instance must be configured with
the addresses of **all** the Editics domains (comma-separated).

.. code-block:: bash

  # This configuration must be identical on all the Parsec Server instances,
  # and any change must be applied by updating & restarting all of them.
  PARSEC_SERVER_ADDR=parsec3://mydomain.com
  PARSEC_EDITICS_SERVER_ADDRS=parsec3://editics0.mydomain.com,parsec3://editics1.mydomain.com

For a given document, both the client and the server determine the concrete instance hosting the
editing session by running the same sharding algorithm (based on the organization, workspace and document ID).

The Editics server instance to which a request is sent is determined by its ``Host`` header
(the Parsec Server relies on it, see the note about the nginx configuration below):
the reverse proxy fronting the instances must route each Editics domain's requests to its own
instance, while preserving the ``Host`` header. In practice this means one ``server`` block
per Editics domain in the nginx configuration.

Deploying using the docker-compose stack
========================================

To enable Editics on :ref:`the docker-compose stack <doc_hosting_deployment_with_docker>`, where the Parsec Server
is reachable at ``https://app.parsec.localhost``, Editics will be served on ``https://editics.app.parsec.localhost``.

#. Configure the web application to be served by the Parsec Server
   (see :ref:`Minimal configuration <doc_hosting_deployment_webapp_minimal>`).

#. Create the env file ``editics/parsec-editics.env`` to configure the Editics domain of the Parsec Server
   (``PARSEC_SERVER_ADDR`` is already defined in ``parsec.env``):

   .. admonition:: editics/parsec-editics.env
      :collapsible: open

      .. literalinclude:: ./parsec-editics.env
         :language: bash

   .. note::

      Add that file in ``services.parsec.env_file[]`` of the docker compose file.

#. Retrieve the patch file for the nginx configuration, which forwards the requests made to ``editics.app.parsec.localhost``
   to the Parsec Server:

   .. admonition:: editics/parsec-nginx.conf.editics.patch
      :collapsible: open

      .. literalinclude:: ./parsec-nginx.conf.editics.patch
         :language: diff

   .. note::

      The ``Host`` header is forwarded as-is to the Parsec Server: it relies on it to identify
      which domain (i.e. main vs editics) the request is addressed to, and hence to only serve
      Editics on this domain.

      Any request whose ``Host`` header doesn't match one of the domains declared as
      ``server_name`` in the nginx configuration is rejected by the catch-all server block.
      Hence a forged ``Host`` header never reaches the Parsec Server, but any legit domain
      must be explicitly declared: each Editics domain requires its own ``server`` block,
      and must be covered by the TLS certificate.

   This patch can be applied with:

   .. code-block:: shell

      patch -t -i editics/parsec-nginx.conf.editics.patch

.. note::

  The path of the different files above contain the ``editics/`` prefix, because that's where those files are stored on our public repository.
  You are free to download them somewhere else, but note that you will need to update the path to ``parsec-editics.env``
  in the docker file (``services.parsec.env_file[]``).

Next you need to start the updated ``docker-compose`` stack:

.. code-block:: shell

   docker compose --file ./parsec-server.docker.yaml up --detach

If you have an already running stack, you need to stop & start the services
(``restart`` is not enough to reload the service configuration):

.. code-block:: shell

   docker compose --file ./parsec-server.docker.yaml stop proxy parsec
   docker compose --file ./parsec-server.docker.yaml up --detach

.. _doc_hosting_deployment_editics_verify:

Verify the deployment
=====================

Once configured, open ``https://editics.mydomain.com/client/home`` in a browser: you should get a **Forbidden** error.

If this URL serves the Parsec application instead, the isolation is not effective and the deployment is not secure.
