"""Failover routing app for Ryu (OpenFlow 1.3).

Start:  ryu-manager controller/failover_app.py

Same as reactive_app.py (table-miss -> controller, packet-in installs the
path for that destination, packet-out), plus failover:

When a port of the primary path goes down, the app switches to the backup
path s1 -> s3 -> s4: it deletes the IPv4 rules on s1, s2, s4 and at once
installs the backup rules for all four destinations on s1, s3, s4.

Nothing is ever flooded: the topology has a loop and ARP is static.
"""

from datetime import datetime

from ryu.controller import ofp_event
from ryu.controller.handler import MAIN_DISPATCHER, set_ev_cls
from ryu.lib.packet import ethernet, ether_types, ipv4, packet

# Reuse the reactive app: add_flow() and the table-miss on switch connect.
from reactive_app import PRIMARY_PATH, ReactiveApp

# Backup path, built from the port table in CLAUDE.md.
# destination IP -> {switch dpid: output port on that switch}
BACKUP_PATH = {
    '10.0.0.100': {1: 5, 3: 2, 4: 3},   # to srv: s1->s3, s3->s4, s4->srv
    '10.0.0.1':   {4: 2, 3: 1, 1: 1},   # to h1:  s4->s3, s3->s1, s1->h1
    '10.0.0.2':   {4: 2, 3: 1, 1: 2},   # to h2:  ...,             s1->h2
    '10.0.0.3':   {4: 2, 3: 1, 1: 3},   # to h3:  ...,             s1->h3
}

# Ports that belong to the primary path: (dpid, port).
# s1 port 4 (to s2), s2 port 1 (to s1), s2 port 2 (to s4), s4 port 1 (to s2)
PRIMARY_PORTS = {(1, 4), (2, 1), (2, 2), (4, 1)}


def now():
    """Time as HH:MM:SS.mmm for the log."""
    return datetime.now().strftime('%H:%M:%S.%f')[:-3]


class FailoverApp(ReactiveApp):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.path = PRIMARY_PATH   # the path table currently in use
        self.failed_over = False   # True once we switched to BACKUP_PATH

    def install_path(self, dst, path):
        """Add "IPv4 to dst -> out_port" (priority 10) on every switch of path."""
        for dpid, out_port in path.items():
            sw = self.datapaths.get(dpid)
            if sw is None:
                continue  # switch not connected (yet)
            parser = sw.ofproto_parser
            match = parser.OFPMatch(eth_type=ether_types.ETH_TYPE_IP, ipv4_dst=dst)
            self.add_flow(sw, 10, match, [parser.OFPActionOutput(out_port)])

    def delete_ipv4_flows(self, dp):
        """Delete every IPv4 rule on switch dp (the table-miss stays)."""
        ofp, parser = dp.ofproto, dp.ofproto_parser
        dp.send_msg(parser.OFPFlowMod(
            datapath=dp, command=ofp.OFPFC_DELETE,
            out_port=ofp.OFPP_ANY, out_group=ofp.OFPG_ANY,
            match=parser.OFPMatch(eth_type=ether_types.ETH_TYPE_IP)))
        # Barrier: the switch finishes the delete before the new adds.
        dp.send_msg(parser.OFPBarrierRequest(dp))

    # Same as ReactiveApp.packet_in, but uses self.path (primary or backup).
    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def packet_in(self, ev):
        msg = ev.msg
        dp = msg.datapath
        ofp, parser = dp.ofproto, dp.ofproto_parser

        # Only IPv4 is routed; everything else is dropped (never flooded).
        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocol(ethernet.ethernet)
        if eth is None or eth.ethertype != ether_types.ETH_TYPE_IP:
            return
        dst = pkt.get_protocol(ipv4.ipv4).dst

        path = self.path.get(dst)
        if path is None:
            self.logger.info('no path for %s, dropped', dst)
            return

        self.install_path(dst, path)
        self.logger.info('%s installed path to %s (packet-in from s%d): %s',
                         now(), dst, dp.id,
                         ', '.join('s%d->port %d' % (d, p)
                                   for d, p in path.items()))

        # Send the packet out of the switch where it arrived.
        out_port = path.get(dp.id)
        if out_port is None:
            return
        dp.send_msg(parser.OFPPacketOut(
            datapath=dp, buffer_id=ofp.OFP_NO_BUFFER, in_port=msg.match['in_port'],
            actions=[parser.OFPActionOutput(out_port)], data=msg.data))

    @set_ev_cls(ofp_event.EventOFPPortStatus, MAIN_DISPATCHER)
    def port_status(self, ev):
        msg = ev.msg
        dp = msg.datapath
        ofp = dp.ofproto
        port = msg.desc.port_no

        # "ip link set ... down" arrives as MODIFY with the LINK_DOWN bit set;
        # a removed port arrives as DELETE. Both mean the port is down.
        down = (msg.reason == ofp.OFPPR_DELETE or
                msg.desc.state & ofp.OFPPS_LINK_DOWN)
        if not down or (dp.id, port) not in PRIMARY_PORTS:
            return
        self.logger.info('%s port down detected: s%d port %d',
                         now(), dp.id, port)
        if self.failed_over:
            return  # already on the backup path (other end of the same link)
        self.failed_over = True
        self.path = BACKUP_PATH

        # 1. Remove the old primary rules.
        for dpid in (1, 2, 4):
            if dpid in self.datapaths:
                self.delete_ipv4_flows(self.datapaths[dpid])
        # 2. Install the backup path for all destinations right away,
        #    so traffic does not wait for new packet-ins.
        for dst, path in BACKUP_PATH.items():
            self.install_path(dst, path)
        self.logger.info('%s backup installed on s1, s3, s4 for %s',
                         now(), ', '.join(BACKUP_PATH))
