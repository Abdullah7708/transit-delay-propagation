#!/usr/bin/env python3
"""
AGENCY TIME - the one place that converts between epochs and GTFS seconds
Capstone: Delay Propagation in Public Transit

THE BUG THIS EXISTS TO PREVENT
------------------------------
GTFS static stop_times are seconds since midnight IN THE AGENCY'S LOCAL
TIME. GTFS-Realtime publishes absolute Unix epochs. Converting between the
two with datetime.fromtimestamp() uses the MACHINE'S timezone - so the same
feed and the same timetable produce different deviations on different
laptops.

Measured on the simulator, same input, same code:

    TZ=UTC                   0 rows written
    TZ=America/New_York      0 rows written
    TZ matching the fixture's generator   6,000 rows written

The failure is silent. When the machine's offset from the agency exceeds
the plausibility guard (|deviation| < 4h), every row is rejected and the
dataset comes out empty with no error. Five weeks of collection would have
produced nothing.

Every epoch<->GTFS-seconds conversion in this project goes through here.
Nothing else may call datetime.fromtimestamp() without a tz argument.
"""
import datetime as dt
from zoneinfo import ZoneInfo

# The agency's clock. Change this and nothing else if you switch agency.
AGENCY_TZ = ZoneInfo("America/New_York")


def service_midnight(service_date):
    """Midnight on a service date, in agency local time, as an aware datetime.

    service_date is the GTFS 'YYYYMMDD' string.
    """
    naive = dt.datetime.strptime(service_date, "%Y%m%d")
    return naive.replace(tzinfo=AGENCY_TZ)


def to_service_seconds(epoch, service_date):
    """Epoch -> seconds since midnight on that service date, agency local.

    Values above 86400 are correct and expected: GTFS uses 25:10:00 for
    after-midnight service, and a trip that began before midnight keeps the
    previous service date.
    """
    moment = dt.datetime.fromtimestamp(epoch, AGENCY_TZ)
    return (moment - service_midnight(service_date)).total_seconds()


def to_epoch(service_seconds, service_date):
    """Seconds since agency midnight -> epoch. The inverse of the above."""
    return (service_midnight(service_date)
            + dt.timedelta(seconds=service_seconds)).timestamp()


def agency_now(epoch=None):
    """The agency's wall clock, for logs and service-hour checks."""
    if epoch is None:
        return dt.datetime.now(AGENCY_TZ)
    return dt.datetime.fromtimestamp(epoch, AGENCY_TZ)


def service_date_for(epoch):
    """The service date an epoch falls on, by the agency's calendar."""
    return agency_now(epoch).strftime("%Y%m%d")
