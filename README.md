**English** | [Deutsch](README.de.md)

# NetBox Dependencies

[NetBox](https://github.com/netbox-community/netbox) plugin to document the dependencies between **business processes,
applications, VMs, clusters, network and power** – and to answer two questions from them: *what is affected when these
objects fail or are maintained?* and *what does this object depend on?*

Made for operations where these questions come up regularly:

- **Patch and update planning:** what is affected when this switch or host is maintained?
- **Business continuity (BCM):** which processes fail, in which order are they restored?
- **NIS2 / ISMS:** how do infrastructure outages affect critical processes – traceable and versioned.
- **Backup planning:** which systems are behind processes with RPO requirements?

## Features

**Data model**

| Object | Purpose |
|---|---|
| Business process | Process with BIA figures (RTO, RPO, MTPD), owner and NIS2 relevance. RTO must not exceed MTPD. |
| Application | Business application or IT service |
| Redundancy group | "At least N of M members must be available", e.g. a switch pair (members: devices, VMs, clusters, circuits) |
| Dependency | Directed edge "source requires target" with type (runs on, requires, authenticates via, data from, power/cooling) and criticality (hard / degraded / none) |

- A dependency exists only once per source, target and type.
- Objects used in a dependency cannot be deleted (remove the dependency first).
- Sources and targets: devices, VMs, clusters, circuits, power panels, power feeds, application services, business
  processes, applications and redundancy groups.

**Impact analysis** (*Dependencies → Impact analysis*, or the button on a device/VM/cluster/... page): choose objects
and a scenario (outage or maintenance). The result lists the affected business processes, applications and other
objects with the level *outage* or *degraded* and the reason, notes on HA VMs (restart / live migration) and data
quality findings; CSV export included. Propagation covers:

- **Power:** power panel → power feed → power port; a PDU counts as a source.
- **Network:** a device fails when it has no path to a core device left. This is derived live from cabling
  (including patch panels), virtual chassis and VPN tunnels – no groups or dependencies needed for switches. Requires the core roles in
  the [settings](#settings); without them, a device only counts as isolated when all its direct cable peers have failed.
- **Network boundaries:** two switches that are only connected via access ports (802.1Q mode, e.g. to pass a single VLAN
  through another network) are treated as separate networks; the other switch and everything behind it is not followed.
  Where a firewall blocks the traffic between two ports, mark the interface with a tag, e.g. the DMZ port of a VPN router:
  the router is then no path from the DMZ to the core.
- **VPN tunnels:** an *active* tunnel between two device interfaces connects them like a cable, so a branch depends on the
  VPN routers on both ends. Hub and spoke: only hub ↔ spoke. The tunnel is also down when all circuits documented at one
  end have failed. Both VPN routers and the switches behind them need a forwarding role.
- **Partial failures:** losing one of several uplinks or power supplies is reported as *degraded*.
- **Stack maintenance:** for planned maintenance, the members of a virtual chassis are treated one by one or as a whole.
- **Cluster quorum:** majority of hosts, optionally with QDevice votes.
- **VMs:** a VM with a host set is bound to it; a VM with only a cluster set is an HA VM.
- **Redundancy groups:** level depends on the required minimum of active members.
- **Dependency edges:** the criticality decides what is passed on.

**Redundancy check** (*Dependencies → Redundancy check*, with CSV export) finds missing or only apparent redundancy:

- single points of failure for power (panel, feed, UPS, PDU) and network (switch, VPN router, circuit of a
  tunnel), with the devices behind them
- devices with several power supplies that depend on a common source, with only one power supply, or with power supplies
  without a documented source
- forwarding devices without a documented path to the core

**Dependency tree** (button on every supported object): what the object *requires* and what it is *required by*, over
several levels, optionally with the direct cable connections.

**Detail pages** of devices, VMs, clusters, circuits, power panels/feeds and services show a compact *Dependencies* card
(number of dependencies, impact analysis) in the left column, and a *Dependencies* tab with the direct dependencies and
buttons for tree, impact analysis and "add dependency". For devices, the tab also shows what is derived from the
documentation: uplinks, power sources and single points of failure.

**Permissions are respected:** the analysis always runs on the complete infrastructure, but objects the user may not
view are never shown – only their number.

## Requirements

- NetBox **4.7** or later

## Installation

The plugin is not published on PyPI. Install it from the GitHub release archive – this works without `git`, also in the
netbox-docker image. Replace `v2.5.0` with the [release](https://github.com/carstenviell/netbox-dependencies/releases)
you want.

**NetBox installed from source (systemd):**

```bash
sudo /opt/netbox/venv/bin/pip install https://github.com/carstenviell/netbox-dependencies/archive/refs/tags/v2.5.0.tar.gz

# keep the plugin when NetBox is upgraded (upgrade.sh reinstalls local_requirements.txt)
echo "https://github.com/carstenviell/netbox-dependencies/archive/refs/tags/v2.5.0.tar.gz" | \
  sudo tee -a /opt/netbox/local_requirements.txt
```

**netbox-docker:** add to `plugin_requirements.txt`

```text
https://github.com/carstenviell/netbox-dependencies/archive/refs/tags/v2.5.0.tar.gz
```

and to `Dockerfile-Plugins` (build `netbox`, `netbox-worker` and `netbox-housekeeping` from it via `docker-compose.override.yml`):

```dockerfile
FROM netboxcommunity/netbox:v4.7
COPY ./plugin_requirements.txt /opt/netbox/
RUN /usr/local/bin/uv pip install -r /opt/netbox/plugin_requirements.txt
```

Enable the plugin in `configuration.py` (Docker: `configuration/plugins.py`):

```python
PLUGINS = [
    # ...
    'netbox_dependencies',
]
```

Apply the migrations and restart:

```bash
cd /opt/netbox/netbox
sudo /opt/netbox/venv/bin/python manage.py migrate
sudo systemctl restart netbox netbox-rq
```

Docker: `docker compose build --no-cache && docker compose up -d` – migrations run automatically at start.

### Settings

*Dependencies → Settings* (superusers only; changes are recorded in the changelog):

| Setting | Meaning | Default |
|---|---|---|
| Core roles | Device roles that are the reference point of the network | empty = network dependencies are not derived |
| Forwarding roles | Device roles that forward traffic towards the core, e.g. distribution and access switches, or firewalls and VPN routers with networks behind them. All other devices are end points: a server with two network cards is no detour. | empty |
| Access ports between switches | Cables between two core or forwarding devices are a network boundary if *both ends* or *at least one end* are in 802.1Q mode *Access*, or they are *always followed*. For LAG members, the mode of the LAG counts. Servers and clients on access ports are not affected. | both ends |
| Tag for network boundaries | Interfaces with this tag are a network boundary between two core or forwarding devices, regardless of the access port setting. One tagged end is sufficient; for LAG members, a tag on the LAG counts too. Servers and clients are not affected. The selected tag cannot be deleted. | empty |
| Stack maintenance | Members of a virtual chassis are maintained *one by one* or the *whole stack* restarts | one by one |
| Stack maintenance exceptions | Virtual chassis to which the opposite applies | empty |
| Report partial failures | Loss of one of several uplinks or power supplies counts as *degraded* | on |
| QDevice votes, tag for VMs without HA | Defaults for the impact analysis | 0 / empty |

### Permissions

| Task | Permission |
|---|---|
| Impact analysis, redundancy check, dependency tree, panel | `netbox_dependencies.view_dependency` |
| View / maintain the model | `view` / `add` / `change` / `delete` on business process, application, redundancy group (member), dependency |

Results only contain objects the user may view (object permissions apply).

### Upgrade

Install the new release archive (also update `local_requirements.txt` / `plugin_requirements.txt`), then `migrate`
and restart (Docker: rebuild).

**To 2.2:** set the core and forwarding roles under *Dependencies → Settings* and compare the impact analysis with your
expectations. Redundancy groups and dependencies that only describe the switch network are then redundant and can be
deleted. The plugin never deletes them itself; they keep working.

### Migration from 1.x (custom objects + custom scripts)

Version 1.x was not a plugin: it used [NetBox Custom Objects](https://github.com/netboxlabs/netbox-custom-objects)
and two custom scripts. 2.0 brings its own models; the data is taken over with a management command (dry run unless
`--commit`, idempotent, the custom objects are not changed):

```bash
sudo /opt/netbox/venv/bin/python /opt/netbox/netbox/manage.py import_custom_objects            # dry run
sudo /opt/netbox/venv/bin/python /opt/netbox/netbox/manage.py import_custom_objects --commit   # import
```

Afterwards remove the old custom scripts and custom links; delete the custom object types once you have checked the
import. Other plugins linking the old script must use the new URL (see below).

### Interface for other plugins

The impact analysis can be opened preselected:
`/plugins/dependencies/impact/?scenario=outage|maintenance&device=<id>&virtualmachine=<id>&cluster=<id>&powerpanel=<id>&powerfeed=<id>&circuit=<id>`
(parameters may repeat). [netbox-patch-management](https://github.com/carstenviell/netbox-patch-management) uses it.

## Language

The user interface is English and ships with a German translation. It follows the language the user selected in
NetBox (*Profile → Preferences → Language*); languages without a translation fall back to English.

## Conventions

1. **VM binding:** a VM with a host set is bound to that host (no HA or pinned). A VM with only a cluster set is an
   HA VM. The impact analysis relies on this.
2. **Redundancy groups** are only for redundancy that is not in the cabling, e.g. two domain controllers or a firewall HA
   pair. Switch networks are derived from cabling and virtual chassis.
3. **No duplicate edges:** VM → cluster, host → cluster, cabling and power are read from the NetBox core objects; do not
   add dependencies for them.

```
Business process "Billing"
  └─ requires [hard] → Application "ERP"
        ├─ runs on [hard] → VM "erp01" ─→ cluster ─→ hosts ─→ network and power (derived)
        └─ authenticates via [hard] → Application "Active Directory"
              └─ runs on [hard] → Redundancy group "DCs" (min. 1 of 2)
```

## Limits

- **Physical path only:** VLANs, spanning tree, routing and bandwidth are not checked, wireless links do not count.
  Management-only interfaces are no data path.
- **Network boundaries (access ports):** the network behind a boundary needs its own device with a core role, otherwise it
  is listed as a finding. Devices that are only supplied through the VLAN passed on still depend on the network in between;
  document this with a dependency if it matters.
- **Network boundaries (tag):** firewall rules are not documented in NetBox, so the tag has to be set by hand. Tag every
  interface that leads into the separated network, for a high-availability pair on both devices: an untagged parallel cable
  still connects the two devices. If the separated network needs the device for something else (e.g. internet access),
  document this with a dependency.
- **VPN tunnels:** only tunnels that end at device interfaces count, not those of virtual machines. Circuits are only
  assigned to a tunnel if they are cabled to the VPN router itself (or its virtual chassis), not to a firewall in front of
  it. A tunnel between two networks that each have their own core device is not followed. Isolated means "no path to the
  core": the local network of a branch may keep working.
- **Circuits with both ends documented** count as a direct connection of the two devices; an outage of the circuit itself
  does not interrupt this path.
- **Power:** a device counts as supplied while one power supply has power. Devices that need several are not modelled.
- **Conservative:** if a cluster loses quorum, all its VMs count as failed.
- **No capacity check:** whether the remaining hosts have enough resources is not checked.
- **Ceph** is not modelled separately; model a storage network with redundancy groups and dependencies.
- **The current host of HA VMs is deliberately not documented** – for a host outage the analysis gives one note per
  cluster.
- **Results are only as good as the data:** missing cabling, power ports or dependencies mean effects are not reported.

## Development

```bash
cd ~/dev/netbox/netbox-docker   # or your NetBox
python manage.py test netbox_dependencies --keepdb
```

The impact and tree engines (`engine.py`) are pure functions; their scenario tests need no database.

## License

[Apache License 2.0](LICENSE), the same license as NetBox.
