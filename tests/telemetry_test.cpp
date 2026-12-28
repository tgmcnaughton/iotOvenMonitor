#include "../firmware/particle/OvenTelemetry.h"
#include <assert.h>
#include <string.h>
#include <iostream>
int main() {
    oven::Telemetry t;
    oven::Reading r{{700,710},{0,0}};
    char out[oven::JSON_SIZE];
    for (uint32_t i=0; i<=75; ++i) t.ingest(i*1000,1700000000+i,r);
    assert(t.mode()==oven::Idle && t.size()==1);
    r.temp[0]=3500;
    assert(t.ingest(76000,1700000076,r) && t.mode()==oven::Changing);
    for (uint32_t i=77; i<100; ++i) { r.temp[0]+=20; t.ingest(i*1000,1700000000+i,r); }
    assert(t.size()==20 && t.mode()==oven::Changing);
    r.temp[1]=oven::INVALID; r.fault[1]=1;
    assert(t.ingest(100000,1700000100,r));
    assert(t.encode(out,sizeof(out)) && strlen(out)<600 && strstr(out,"null"));
    std::cout<<out<<"\n";
    for (uint32_t i=101; i<=116; ++i) t.ingest(i*1000,1700000000+i,r);
    assert(t.mode()==oven::Warm);
    t.ingest(117000,0,r); assert(t.size()==0);
    assert(t.ingest(118000,1700000118,r) && t.size()==1);
    assert(t.ingest(119000,1700000117,r) && t.size()==1);
    oven::Telemetry wrap; wrap.ingest(0xfffffc00,1700000000,r);
    assert(wrap.ingest(0x400,1700000002,r));
    assert(wrap.encode(out,sizeof(out)));
    oven::Telemetry max;
    oven::Reading extreme{{-4000,25000},{0,0}};
    for (uint32_t i=0;i<20;i++) max.ingest(i*1000,1700000000+i,extreme);
    assert(max.encode(out,sizeof(out)));
    // Both probes must be below the threshold; cooling below 200 uses five minutes.
    oven::Telemetry cd;
    oven::Reading cr{{2010,1510},{0,0}};
    auto feed = [&](uint32_t sec) { return cd.ingest(sec*1000,1700000000+sec,cr); };
    feed(1);
    cr.temp[0]=1999; assert(feed(2) && cd.mode()==oven::Cooling);
    cr.temp[0]=1900; assert(!feed(3));
    assert(!feed(301));
    assert(feed(302));
    cr.temp[0]=999; cr.temp[1]=999; assert(feed(303) && cd.mode()==oven::Idle);
    assert(!feed(2102));
    assert(feed(2103));
    // Even gradual reheating is detected relative to the lowest reading.
    cr.temp[0]=980; assert(!feed(2104));
    cr.temp[0]=985; assert(!feed(2105));
    cr.temp[0]=990; assert(feed(2106) && cd.mode()==oven::Changing);
    oven::Telemetry mixed;
    oven::Reading mr{{900,2010},{0,0}};
    mixed.ingest(1000,1700000001,mr);
    mr.temp[0]=850; mixed.ingest(2000,1700000002,mr);
    assert(mixed.mode()==oven::Changing);
    oven::Telemetry fault;
    oven::Reading fr{{900,900},{0,0}};
    fault.ingest(1000,1700000001,fr); assert(fault.mode()==oven::Idle);
    fr.temp[0]=oven::INVALID; fr.fault[0]=1;
    assert(fault.ingest(2000,1700000002,fr) && fault.mode()==oven::Changing);
    assert(oven::publishMs(oven::Cooling)==300000 && oven::recordMs(oven::Cooling)==300000);
    assert(oven::publishMs(oven::Idle)==1800000 && oven::recordMs(oven::Idle)==1800000);
    std::cout<<"PASS\n";
}
