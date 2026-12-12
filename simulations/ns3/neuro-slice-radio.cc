
#include "ns3/internet-module.h"
#include "ns3/network-module.h"
#include <functional>
#include <algorithm>
#include <numeric>
#include "ns3/nr-mac-scheduler-ofdma-qos.h"
#include <iomanip>
#include <vector>
#include <array>
#include <cmath>

#include "ns3/mobility-module.h"
#include <fstream>
#include <sstream>
#include <map>
#include <string>
#include <set>
// Copyright (c) 2019 Centre Tecnologic de Telecomunicacions de Catalunya (CTTC)
//
// SPDX-License-Identifier: GPL-2.0-only

/**
 * @ingroup examples
 * @file cttc-nr-demo.cc
 * @brief A cozy, simple, NR demo (in a tutorial style)
 *
 * Notice: this entire program uses technical terms defined by the 3GPP TS 38.300 [1].
 *
 * This example describes how to setup a simulation using the 3GPP channel model from TR 38.901 [2].
 * This example consists of a simple grid topology, in which you
 * can choose the number of gNbs and UEs. Have a look at the possible parameters
 * to know what you can configure through the command line.
 *
 * With the default configuration, the example will create two flows that will
 * go through two different subband numerologies (or bandwidth parts). For that,
 * specifically, two bands are created, each with a single CC, and each CC containing
 * one bandwidth part.
 *
 * The example will print on-screen the end-to-end result of one (or two) flows,
 * as well as writing them on a file.
 *
 * \code{.unparsed}
$ ./ns3 run "cttc-nr-demo --PrintHelp"
    \endcode
 *
 */

// NOLINTBEGIN
// clang-format off

/**
 * Useful references that will be used for this tutorial:
 * [1] <a href="https://portal.3gpp.org/desktopmodules/Specifications/SpecificationDetails.aspx?specificationId=3191">3GPP TS 38.300</a>
 * [2] <a href="https://portal.3gpp.org/desktopmodules/Specifications/SpecificationDetails.aspx?specificationId=3173">3GPP channel model from TR 38.901</a>
 * [3] <a href="https://www.nsnam.org/docs/release/3.38/tutorial/html/tweaking.html#using-the-logging-module">ns-3 documentation</a>
 */

// clang-format on
// NOLINTEND

/*
 * Include part. Often, you will have to include the headers for an entire module;
 * do that by including the name of the module you need with the suffix "-module.h".
 */

#include "ns3/antenna-module.h"
#include "ns3/applications-module.h"
#include "ns3/buildings-module.h"
#include "ns3/config-store-module.h"
#include "ns3/core-module.h"
#include "ns3/flow-monitor-module.h"
#include "ns3/internet-apps-module.h"
#include "ns3/internet-module.h"
#include "ns3/mobility-module.h"
#include "ns3/nr-module.h"
#include "ns3/point-to-point-module.h"

/*
 * Use, always, the namespace ns3. All the NR classes are inside such namespace.
 */
using namespace ns3;

/*
 * With this line, we will be able to see the logs of the file by enabling the
 * component "CttcNrDemo".
 * Further information on how logging works can be found in the ns-3 documentation [3].
 */
NS_LOG_COMPONENT_DEFINE("CttcNrDemo");
// Expose the installed scheduler's protected bandwidth getter without modifying NR sources.
class NeuroSliceScheduler : public NrMacSchedulerOfdmaQos
{
public:
    static TypeId GetTypeId()
    {
        static TypeId tid = TypeId("ns3::NeuroSliceScheduler")
            .SetParent<NrMacSchedulerOfdmaQos>().SetGroupName("Nr")
            .AddConstructor<NeuroSliceScheduler>();
        return tid;
    }
    uint16_t Width() const { return GetBandwidthInRbg(); }
};
NS_OBJECT_ENSURE_REGISTERED(NeuroSliceScheduler);


int
main(int argc, char* argv[])
{
    /*
     * Variables that represent the parameters we will accept as input by the
     * command line. Each of them is initialized with a default value, and
     * possibly overridden below when command-line arguments are parsed.
     */
    // Scenario parameters (that we will use inside this script):
    uint16_t gNbNum = 1;
    uint16_t ueNumPergNb = 2;
    bool logging = false;
    bool doubleOperationalBand = true;

    // Traffic parameters (that we will use inside this script):
    uint32_t udpPacketSizeULL = 100;
    uint32_t udpPacketSizeBe = 1252;
    uint32_t lambdaULL = 10000;
    uint32_t lambdaBe = 10000;

    // Simulation parameters. Please don't use double to indicate seconds; use
    // ns-3 Time values which use integers to avoid portability issues.
    Time simTime = MilliSeconds(1000);
    Time udpAppStartTime = MilliSeconds(400);

    // NR parameters (Reference: 3GPP TR 38.901 V17.0.0 (Release 17)
    // Table 7.8-1 for the power and BW).
    // In this example the BW has been split into two BWPs
    // We will take the input from the command line, and then we
    // will pass them inside the NR module.
    uint16_t numerologyBwp1 = 4;
    double centralFrequencyBand1 = 28e9;
    double bandwidthBand1 = 50e6;
    uint16_t numerologyBwp2 = 2;
    double centralFrequencyBand2 = 28.2e9;
    double bandwidthBand2 = 50e6;
    double totalTxPower = 35;

    // Where we will store the output files.
    std::string simTag = "four-slice-static-flowmonitor.txt";
    std::string outputDir = "./";
    std::string policy = "equal";

    /*
     * From here, we instruct the ns3::CommandLine class of all the input parameters
     * that we may accept as input, as well as their description, and the storage
     * variable.
     */
    CommandLine cmd(__FILE__);

    cmd.AddValue("gNbNum", "The number of gNbs in multiple-ue topology", gNbNum);
    cmd.AddValue("ueNumPergNb", "The number of UE per gNb in multiple-ue topology", ueNumPergNb);
    cmd.AddValue("logging", "Enable logging", logging);
    cmd.AddValue("doubleOperationalBand",
                 "If true, simulate two operational bands with one CC for each band,"
                 "and each CC will have 1 BWP that spans the entire CC.",
                 doubleOperationalBand);
    cmd.AddValue("packetSizeUll",
                 "packet size in bytes to be used by ultra low latency traffic",
                 udpPacketSizeULL);
    cmd.AddValue("packetSizeBe",
                 "packet size in bytes to be used by best effort traffic",
                 udpPacketSizeBe);
    cmd.AddValue("lambdaUll",
                 "Number of UDP packets in one second for ultra low latency traffic",
                 lambdaULL);
    cmd.AddValue("lambdaBe",
                 "Number of UDP packets in one second for best effort traffic",
                 lambdaBe);
    cmd.AddValue("simTime", "Simulation time", simTime);
    cmd.AddValue("numerologyBwp1", "The numerology to be used in bandwidth part 1", numerologyBwp1);
    cmd.AddValue("centralFrequencyBand1",
                 "The system frequency to be used in band 1",
                 centralFrequencyBand1);
    cmd.AddValue("bandwidthBand1", "The system bandwidth to be used in band 1", bandwidthBand1);
    cmd.AddValue("numerologyBwp2", "The numerology to be used in bandwidth part 2", numerologyBwp2);
    cmd.AddValue("centralFrequencyBand2",
                 "The system frequency to be used in band 2",
                 centralFrequencyBand2);
    cmd.AddValue("bandwidthBand2", "The system bandwidth to be used in band 2", bandwidthBand2);
    cmd.AddValue("totalTxPower",
                 "total tx power that will be proportionally assigned to"
                 " bands, CCs and bandwidth parts depending on each BWP bandwidth ",
                 totalTxPower);
    cmd.AddValue("simTag",
                 "tag to be appended to output filenames to distinguish simulation campaigns",
                 simTag);
    cmd.AddValue("outputDir", "directory where to store simulation results", outputDir);

    // Parse the command line
    cmd.AddValue("policy", "Allocation schedule name", policy);
    cmd.Parse(argc, argv);
    NS_ABORT_MSG_IF(policy != "equal" && policy != "fixed_perception" && policy != "heuristic" && policy != "ppo" && policy != "ppo_no_guard", "Unknown policy");
    NS_ABORT_MSG_IF(bandwidthBand1 != bandwidthBand2 || numerologyBwp1 != numerologyBwp2, "Use equal bandwidth and numerology");
    simTag = "four-dynamic-" + policy + "-flowmonitor.txt";
    NS_ABORT_MSG_IF(gNbNum != 1 || ueNumPergNb != 7 || !doubleOperationalBand,
                    "Four-slice experiment requires one gNB, seven UEs and two BWPs");

    /*
     * Check if the frequency is in the allowed range.
     * If you need to add other checks, here is the best position to put them.
     */
    NS_ABORT_IF(centralFrequencyBand1 < 0.5e9 && centralFrequencyBand1 > 100e9);
    NS_ABORT_IF(centralFrequencyBand2 < 0.5e9 && centralFrequencyBand2 > 100e9);

    /*
     * If the logging variable is set to true, enable the log of some components
     * through the code. The same effect can be obtained through the use
     * of the NS_LOG environment variable:
     *
     * export NS_LOG="UdpClient=level_info|prefix_time|prefix_func|prefix_node:UdpServer=..."
     *
     * Usually, the environment variable way is preferred, as it is more customizable,
     * and more expressive.
     */
    if (logging)
    {
        LogComponentEnable("UdpClient", LOG_LEVEL_INFO);
        LogComponentEnable("UdpServer", LOG_LEVEL_INFO);
        LogComponentEnable("NrPdcp", LOG_LEVEL_INFO);
    }

    /*
     * In general, attributes for the NR module are typically configured in NrHelper.  However, some
     * attributes need to be configured globally through the Config::SetDefault() method. Below is
     * an example: if you want to make the RLC buffer very large, you can pass a very large integer
     * here.
     */
    Config::SetDefault("ns3::NrRlcUm::MaxTxBufferSize", UintegerValue(999999999));

    /*
     * Create the scenario. In our examples, we heavily use helpers that setup
     * the gnbs and ue following a pre-defined pattern. Please have a look at the
     * GridScenarioHelper documentation to see how the nodes will be distributed.
     */
    GridScenarioHelper gridScenario;
    gridScenario.SetRows(1);
    gridScenario.SetColumns(gNbNum);
    // All units below are in meters
    gridScenario.SetHorizontalBsDistance(10.0);
    gridScenario.SetVerticalBsDistance(10.0);
    gridScenario.SetBsHeight(10);
    gridScenario.SetUtHeight(1.5);
    // must be set before BS number
    gridScenario.SetSectorization(GridScenarioHelper::SINGLE);
    gridScenario.SetBsNumber(gNbNum);
    gridScenario.SetUtNumber(ueNumPergNb * gNbNum);
    gridScenario.SetScenarioHeight(3); // Create a 3x3 scenario where the UE will
    gridScenario.SetScenarioLength(3); // be distributed.
    gridScenario.CreateScenario();

    // NEURO-SLICE SUMO mobility replay

    auto neuroUes = gridScenario.GetUserTerminals();

    NS_ABORT_MSG_IF(neuroUes.GetN() != 7,
                    "NEURO-SLICE requires seven vehicles");

    std::map<std::string, uint32_t> vehicleMap = {
        {"Emergency_Car", 0},
        {"Follower_1", 1},
        {"Follower_2", 2},
        {"Follower_3", 3},
        {"Other_Car_1", 4},
        {"Other_Car_2", 5},
        {"Other_Car_3", 6}
    };

    // Position base station near the highway
    gridScenario.GetBaseStations().Get(0)
        ->GetObject<MobilityModel>()
        ->SetPosition(Vector(500, 30, 10));

    std::ifstream mobilityFile(
        "neuro-data/braking_demo_results.csv");

    NS_ABORT_MSG_IF(!mobilityFile.is_open(),
                    "Cannot open SUMO mobility CSV");

    std::string line;
    std::getline(mobilityFile, line);

    uint32_t updateCount = 0;
    std::set<std::string> initializedVehicles;

    while (std::getline(mobilityFile, line))
    {
        std::stringstream ss(line);

        std::string timeStr, vehicleId;
        std::string speed, acceleration;
        std::string position, lane, state;

        std::getline(ss, timeStr, ',');
        std::getline(ss, vehicleId, ',');
        std::getline(ss, speed, ',');
        std::getline(ss, acceleration, ',');
        std::getline(ss, position, ',');
        std::getline(ss, lane, ',');
        std::getline(ss, state, ',');

        if (vehicleMap.count(vehicleId) == 0)
        {
            continue;
        }

        double t = std::stod(timeStr);
        double x = std::stod(position);
        double y = (lane == "E0_0") ? -4.8 : -1.6;

        uint32_t index = vehicleMap.at(vehicleId);

        Ptr<MobilityModel> mobility =
            neuroUes.Get(index)->GetObject<MobilityModel>();

        Vector pos(x, y, 1.5);

        if (initializedVehicles.insert(vehicleId).second)
        {
            mobility->SetPosition(pos);

            std::cout << "Vehicle mapped: "
                      << vehicleId << " -> UE "
                      << index << std::endl;
        }

        Simulator::Schedule(
            Seconds(t),
            &MobilityModel::SetPosition,
            mobility,
            pos);

        updateCount++;
    }

    NS_ABORT_MSG_IF(initializedVehicles.size() != 7,
                    "Missing SUMO vehicle data");

    mobilityFile.close();

    std::cout << "\nNEURO-SLICE MOBILITY INTEGRATION"
              << std::endl;

    std::cout << "SUMO vehicles: 7" << std::endl;

    std::cout << "Mobility updates loaded: "
              << updateCount << std::endl;

    std::cout << "SUMO mobility replay enabled\n"
              << std::endl;



    /*
     * Create two different NodeContainer for the different traffic type.
     * In ueLowLat we will put the UEs that will receive low-latency traffic,
     * while in ueVoice we will put the UEs that will receive the voice traffic.
     */
    NodeContainer ueLowLatContainer;
    NodeContainer ueVoiceContainer;

    for (uint32_t j = 0; j < gridScenario.GetUserTerminals().GetN(); ++j)
    {
        Ptr<Node> ue = gridScenario.GetUserTerminals().Get(j);
        if (j % 2 == 0)
        {
            ueLowLatContainer.Add(ue);
        }
        else
        {
            ueVoiceContainer.Add(ue);
        }
    }

    /*
     * TODO: Add a print, or a plot, that shows the scenario.
     */
    NS_LOG_INFO("Creating " << gridScenario.GetUserTerminals().GetN() << " user terminals and "
                            << gridScenario.GetBaseStations().GetN() << " gNBs");

    /*
     * Setup the NR module. We create the various helpers needed for the
     * NR simulation:
     * - nrEpcHelper, which will setup the core network
     * - IdealBeamformingHelper, which takes care of the beamforming part
     * - NrHelper, which takes care of creating and connecting the various
     * part of the NR stack
     * - NrChannelHelper, which takes care of the spectrum channel
     */
    Ptr<NrPointToPointEpcHelper> nrEpcHelper = CreateObject<NrPointToPointEpcHelper>();
    Ptr<IdealBeamformingHelper> idealBeamformingHelper = CreateObject<IdealBeamformingHelper>();
    Ptr<NrHelper> nrHelper = CreateObject<NrHelper>();

    // Put the pointers inside nrHelper
    nrHelper->SetBeamformingHelper(idealBeamformingHelper);
    nrHelper->SetEpcHelper(nrEpcHelper);

    /*
     * Spectrum division. We create two operational bands, each of them containing
     * one component carrier, and each CC containing a single bandwidth part
     * centered at the frequency specified by the input parameters.
     * Each spectrum part length is, as well, specified by the input parameters.
     * Both operational bands will use the StreetCanyon channel modeling.
     */
    BandwidthPartInfoPtrVector allBwps;
    CcBwpCreator ccBwpCreator;
    const uint8_t numCcPerBand = 1; // in this example, both bands have a single CC

    // Create the configuration for the CcBwpHelper. SimpleOperationBandConf creates
    // a single BWP per CC
    CcBwpCreator::SimpleOperationBandConf bandConf1(centralFrequencyBand1,
                                                    bandwidthBand1,
                                                    numCcPerBand);

    // Create the band and install the channel into it
    OperationBandInfo band1 = ccBwpCreator.CreateOperationBandContiguousCc(bandConf1);
    // Set the channel for the band
    CcBwpCreator::SimpleOperationBandConf bandConf2(centralFrequencyBand2,
                                                    bandwidthBand2,
                                                    numCcPerBand);
    OperationBandInfo band2 = ccBwpCreator.CreateOperationBandContiguousCc(bandConf2);
    CcBwpCreator::SimpleOperationBandConf bandConf3(centralFrequencyBand2 + 100e6, bandwidthBand1, 1);
    CcBwpCreator::SimpleOperationBandConf bandConf4(centralFrequencyBand2 + 200e6, bandwidthBand1, 1);
    OperationBandInfo band3 = ccBwpCreator.CreateOperationBandContiguousCc(bandConf3);
    OperationBandInfo band4 = ccBwpCreator.CreateOperationBandContiguousCc(bandConf4);

    /*
     * The configured spectrum division is:
     * ------------Band1--------------|--------------Band2-----------------
     * ------------CC1----------------|--------------CC2-------------------
     * ------------BWP1---------------|--------------BWP2------------------
     */

    /*
     * Start to account for the bandwidth used by the example, as well as
     * the total power that has to be divided among the BWPs.
     */
    double x = pow(10, totalTxPower / 10);
    double totalBandwidth = bandwidthBand1;
    /**
     * The channel is configured by this helper using a combination of the scenario, the channel
     * condition model, and the fading model.
     */

    Ptr<NrChannelHelper> channelHelper = CreateObject<NrChannelHelper>();
    channelHelper->ConfigureFactories("UMi", "Default", "ThreeGpp");
    /**
     * Use channelHelper API to define the attributes for the channel model (condition, pathloss and
     * spectrum)
     */
    channelHelper->SetChannelConditionModelAttribute("UpdatePeriod", TimeValue(MilliSeconds(0)));
    channelHelper->SetPathlossAttribute("ShadowingEnabled", BooleanValue(false));
    /*
     * if not single band simulation, initialize and setup power in the second band.
     * Install channel and pathloss, plus other things inside single or both bands.
     */
    if (doubleOperationalBand)
    {
        channelHelper->AssignChannelsToBands({band1, band2, band3, band4});
        totalBandwidth += bandwidthBand2 + 2 * bandwidthBand1;
        allBwps = CcBwpCreator::GetAllBwps({band1, band2, band3, band4});
    }
    else
    {
        channelHelper->AssignChannelsToBands({band1});
        allBwps = CcBwpCreator::GetAllBwps({band1});
    }

    /*
     * allBwps contains all the spectrum configuration needed for the nrHelper.
     *
     * Now, we can setup the attributes. We can have three kind of attributes:
     * (i) parameters that are valid for all the bandwidth parts and applies to
     * all nodes, (ii) parameters that are valid for all the bandwidth parts
     * and applies to some node only, and (iii) parameters that are different for
     * every bandwidth parts. The approach is:
     *
     * - for (i): Configure the attribute through the helper, and then install;
     * - for (ii): Configure the attribute through the helper, and then install
     * for the first set of nodes. Then, change the attribute through the helper,
     * and install again;
     * - for (iii): Install, and then configure the attributes by retrieving
     * the pointer needed, and calling "SetAttribute" on top of such pointer.
     *
     */

    Packet::EnableChecking();
    Packet::EnablePrinting();

    /*
     *  Case (i): Attributes valid for all the nodes
     */
    // Beamforming method
    idealBeamformingHelper->SetAttribute("BeamformingMethod",
                                         TypeIdValue(DirectPathBeamforming::GetTypeId()));

    // Core latency
    nrEpcHelper->SetAttribute("S1uLinkDelay", TimeValue(MilliSeconds(0)));

    // Antennas for all the UEs
    nrHelper->SetUeAntennaAttribute("NumRows", UintegerValue(2));
    nrHelper->SetUeAntennaAttribute("NumColumns", UintegerValue(4));
    nrHelper->SetUeAntennaAttribute("AntennaElement",
                                    PointerValue(CreateObject<IsotropicAntennaModel>()));

    // Antennas for all the gNbs
    nrHelper->SetGnbAntennaAttribute("NumRows", UintegerValue(4));
    nrHelper->SetGnbAntennaAttribute("NumColumns", UintegerValue(8));
    nrHelper->SetGnbAntennaAttribute("AntennaElement",
                                     PointerValue(CreateObject<IsotropicAntennaModel>()));

    uint32_t bwpIdForLowLat = 0;
    uint32_t bwpIdForVoice = 0;
    if (doubleOperationalBand)
    {
        bwpIdForVoice = 1;
        bwpIdForLowLat = 0;
    }

    // gNb routing between Bearer and bandwidh part
    nrHelper->SetGnbBwpManagerAlgorithmAttribute("NGBR_LOW_LAT_EMBB",
                                                 UintegerValue(bwpIdForLowLat));
    nrHelper->SetGnbBwpManagerAlgorithmAttribute("GBR_CONV_VOICE", UintegerValue(bwpIdForVoice));

    /*
     * We miss many other parameters. By default, not configuring them is equivalent
     * to use the default values. Please, have a look at the documentation to see
     * what are the default values for all the attributes you are not seeing here.
     */

    /*
     * Case (ii): Attributes valid for a subset of the nodes
     */

    // NOT PRESENT IN THIS SIMPLE EXAMPLE

    /*
     * We have configured the attributes we needed. Now, install and get the pointers
     * to the NetDevices, which contains all the NR stack:
     */


    // NEURO-SLICE uplink power
    nrHelper->SetUePhyAttribute(
        "TxPower", DoubleValue(23.0));

    
    // NEURO-SLICE static QoS mapping

    nrHelper->SetGnbBwpManagerAlgorithmAttribute(
        "NGBR_LOW_LAT_EMBB", UintegerValue(0));

    nrHelper->SetUeBwpManagerAlgorithmAttribute(
        "NGBR_LOW_LAT_EMBB", UintegerValue(0));

    nrHelper->SetGnbBwpManagerAlgorithmAttribute(
        "NGBR_VIDEO_TCP_DEFAULT", UintegerValue(1));

    nrHelper->SetUeBwpManagerAlgorithmAttribute(
        "NGBR_VIDEO_TCP_DEFAULT", UintegerValue(1));

    // Preserve original safety/cooperative and perception/mapping BWP grouping.
    for (const auto& entry : std::array<std::pair<std::string, uint32_t>, 2>{{
             {"NGBR_V2X", 2}, {"NGBR_VIDEO_TCP_OPERATOR", 3}}})
    {
        nrHelper->SetGnbBwpManagerAlgorithmAttribute(entry.first, UintegerValue(entry.second));
        nrHelper->SetUeBwpManagerAlgorithmAttribute(entry.first, UintegerValue(entry.second));
    }

    nrHelper->SetSchedulerTypeId(NeuroSliceScheduler::GetTypeId());
    nrHelper->SetSchedulerAttribute("EnableHarqReTx", BooleanValue(false));
    NetDeviceContainer gnbNetDev =
        nrHelper->InstallGnbDevice(gridScenario.GetBaseStations(), allBwps);
    NetDeviceContainer ueLowLatNetDev = nrHelper->InstallUeDevice(ueLowLatContainer, allBwps);
    NetDeviceContainer ueVoiceNetDev = nrHelper->InstallUeDevice(ueVoiceContainer, allBwps);

    NetDeviceContainer ueNetDevs;
    ueNetDevs.Add(ueLowLatNetDev);
    ueNetDevs.Add(ueVoiceNetDev);
    nrHelper->AssignStreams({.scenario = &gridScenario, .gnbDevs = gnbNetDev, .ueDevs = ueNetDevs});
    /*
     * Case (iii): Go node for node and change the attributes we have to setup
     * per-node.
     */

    // Get the first netdevice (gnbNetDev.Get (0)) and the first bandwidth part (0)
    // and set the attribute.
    NrHelper::GetGnbPhy(gnbNetDev.Get(0), 0)
        ->SetAttribute("Numerology", UintegerValue(numerologyBwp1));
    NrHelper::GetGnbPhy(gnbNetDev.Get(0), 0)
        ->SetAttribute("TxPower", DoubleValue(10 * log10((bandwidthBand1 / totalBandwidth) * x)));

    if (doubleOperationalBand)
    {
        // Get the first netdevice (gnbNetDev.Get (0)) and the second bandwidth part (1)
        // and set the attribute.
        NrHelper::GetGnbPhy(gnbNetDev.Get(0), 1)
            ->SetAttribute("Numerology", UintegerValue(numerologyBwp2));
        NrHelper::GetGnbPhy(gnbNetDev.Get(0), 1)
            ->SetTxPower(10 * log10((bandwidthBand2 / totalBandwidth) * x));
    }

    for (uint32_t b = 2; b < 4; ++b)
    {
        NrHelper::GetGnbPhy(gnbNetDev.Get(0), b)->SetAttribute("Numerology", UintegerValue(numerologyBwp1));
        NrHelper::GetGnbPhy(gnbNetDev.Get(0), b)->SetTxPower(10 * log10((bandwidthBand1 / totalBandwidth) * x));
    }
    // From here, it is standard NS3. In the future, we will create helpers
    // for this part as well.

    auto [remoteHost, remoteHostIpv4Address] =
        nrEpcHelper->SetupRemoteHost("100Gb/s", 2500, Seconds(0.000));

    InternetStackHelper internet;

    internet.Install(gridScenario.GetUserTerminals());

    Ipv4InterfaceContainer ueLowLatIpIface =
        nrEpcHelper->AssignUeIpv4Address(NetDeviceContainer(ueLowLatNetDev));
    Ipv4InterfaceContainer ueVoiceIpIface =
        nrEpcHelper->AssignUeIpv4Address(NetDeviceContainer(ueVoiceNetDev));

    // attach UEs to the closest gNB
    
    // NEURO-SLICE bidirectional radio pattern
    NrHelper::GetGnbPhy(gnbNetDev.Get(0), 0)
        ->SetAttribute("Pattern",
            StringValue("DL|S|UL|UL|UL|DL|S|UL|UL|UL|"));

    NrHelper::GetGnbPhy(gnbNetDev.Get(0), 1)
        ->SetAttribute("Pattern",
            StringValue("DL|S|UL|UL|UL|DL|S|UL|UL|UL|"));

nrHelper->AttachToClosestGnb(ueLowLatNetDev, gnbNetDev);
    nrHelper->AttachToClosestGnb(ueVoiceNetDev, gnbNetDev);

    /*
     * Traffic part. Install two kind of traffic: low-latency and voice, each
     * identified by a particular source port.
     */
    
    
    // Four logical QoS flows, preserving the two existing physical BWPs.
    const std::array<NrQosFlow::FiveQi, 4> sliceQos = {
        NrQosFlow::NGBR_LOW_LAT_EMBB, NrQosFlow::NGBR_VIDEO_TCP_DEFAULT,
        NrQosFlow::NGBR_V2X, NrQosFlow::NGBR_VIDEO_TCP_OPERATOR};
    for (uint32_t i = 0; i < ueNetDevs.GetN(); ++i)
    {
        for (uint32_t slice = 0; slice < 4; ++slice)
        {
            const uint16_t port = 9000 + slice;
            NrQosFlow flow(sliceQos[slice]);
            Ptr<NrQosRule> rule = Create<NrQosRule>();
            NrQosRule::PacketFilter ul;
            ul.direction = NrQosRule::UPLINK;
            ul.remotePortStart = port;
            ul.remotePortEnd = port;
            rule->Add(ul);
            if (slice == 0)
            {
                NrQosRule::PacketFilter dl;
                dl.direction = NrQosRule::DOWNLINK;
                dl.localPortStart = port;
                dl.localPortEnd = port;
                rule->Add(dl);
            }
            nrHelper->ActivateDedicatedQosFlow(ueNetDevs.Get(i), flow, rule);
        }
    }

// NEURO-SLICE V2X COMMUNICATION

    struct V2xProfile
    {
        std::string name;
        uint32_t bytes;
        double intervalMs;
        double deadlineMs;
    };

    std::vector<V2xProfile> profiles = {
        {"EBA",     250,     0.0,   3.0},
        {"CAM",    2000,    16.67, 20.0},
        {"LiDAR", 12000,    12.5,  50.0},
        {"CPM",    1500,   100.0,  10.0},
        {"HD Map",12000,   250.0, 500.0}
    };

    struct V2xStats
    {
        uint64_t sent = 0;
        uint64_t received = 0;
        uint64_t onTime = 0;
        uint64_t late = 0;
        double delaySum = 0;
    };

    std::array<V2xStats, 5> v2xStats{};

    std::vector<std::string> vehicleNames = {
        "Emergency_Car",
        "Follower_1",
        "Follower_2",
        "Follower_3",
        "Other_Car_1",
        "Other_Car_2",
        "Other_Car_3"
    };

    std::vector<Ipv4Address> vehicleIps;
    std::vector<Ptr<Socket>> vehicleSockets;

    Ipv4StaticRoutingHelper routingHelper;

    const uint16_t v2xPort = 9000;

    for (uint32_t i = 0; i < neuroUes.GetN(); ++i)
    {
        auto node = neuroUes.Get(i);
        auto ipv4 = node->GetObject<Ipv4>();

        Ipv4Address ip;
        uint32_t interfaceIndex = 0;

        for (uint32_t j = 1;
             j < ipv4->GetNInterfaces(); ++j)
        {
            if (ipv4->GetNAddresses(j) > 0)
            {
                ip = ipv4->GetAddress(j, 0).GetLocal();
                interfaceIndex = j;
                break;
            }
        }

        NS_ABORT_MSG_IF(interfaceIndex == 0,
                        "Vehicle IP interface missing");

        routingHelper.GetStaticRouting(ipv4)
            ->SetDefaultRoute(
                nrEpcHelper->GetUeDefaultGatewayAddress(),
                interfaceIndex);

        vehicleIps.push_back(ip);

        auto socket = Socket::CreateSocket(
            node, UdpSocketFactory::GetTypeId());

        NS_ABORT_MSG_IF(
            socket->Bind(InetSocketAddress(
                Ipv4Address::GetAny(), v2xPort)) != 0,
            "Vehicle socket bind failed");

        vehicleSockets.push_back(socket);

        std::cout << vehicleNames[i]
                  << " IP: " << ip << std::endl;
    }

    auto edgeSocket = Socket::CreateSocket(
        remoteHost, UdpSocketFactory::GetTypeId());

    NS_ABORT_MSG_IF(
        edgeSocket->Bind(InetSocketAddress(
            Ipv4Address::GetAny(), v2xPort)) != 0,
        "Edge socket bind failed");

    // Use packet payload metadata to track each packet.

    struct PacketMeta
    {
        uint32_t trafficClass;
        uint32_t sender;
        uint32_t receiver;
        uint64_t createdNs;
    };

    static std::map<uint64_t, PacketMeta> packetInfo;
    static uint64_t nextPacketId = 0;

    static std::array<V2xStats, 5>* resultStats;
    resultStats = &v2xStats;

    static std::vector<V2xProfile>* activeProfiles;
    activeProfiles = &profiles;

    static std::vector<Ipv4Address>* activeIps;
    activeIps = &vehicleIps;

    static Ptr<Socket> relaySocket;
    relaySocket = edgeSocket;

    static std::ofstream offeredLog("neuro-data/dynamic_" + policy + "_offered.csv");
    static std::ofstream packetLog("neuro-data/dynamic_" + policy + "_received.csv");
    NS_ABORT_MSG_IF(!offeredLog || !packetLog, "Cannot open output CSV");
    offeredLog << "timestamp,vehicle_id,traffic_type,event_type,event_id,packet_size_bits,deadline_ms,priority\n";
    static const std::array<std::string, 7> offeredNames = {
        "Emergency_Car", "Follower_1", "Follower_2", "Follower_3",
        "Other_Car_1", "Other_Car_2", "Other_Car_3"};

    packetLog << "packet_id,traffic_type,sender,"
                 "receiver,tx_ms,rx_ms,delay_ms,"
                 "deadline_ms,status\n";

    // Send a packet and store its original timestamp.

    auto sendPacket = +[](
        Ptr<Socket> socket,
        Ipv4Address destination,
        uint32_t trafficClass,
        uint32_t sender,
        uint32_t receiver)
    {
        uint64_t id = ++nextPacketId;

        uint64_t now = Simulator::Now().GetNanoSeconds();

        packetInfo[id] = {
            trafficClass, sender, receiver, now
        };

        uint32_t size =
            (*activeProfiles)[trafficClass].bytes;

        std::vector<uint8_t> payload(size, 0);

        for (uint32_t i = 0; i < 8; ++i)
        {
            payload[i] = (id >> (8 * i)) & 0xff;
        }

        Ptr<Packet> packet = Create<Packet>(
            payload.data(), size);

        (*resultStats)[trafficClass].sent++;
        offeredLog << std::fixed << std::setprecision(6) << now / 1e6 << ","
                   << offeredNames.at(sender) << "," << (*activeProfiles)[trafficClass].name
                   << "," << (trafficClass == 0 ? "emergency,EBA_1" : "normal,")
                   << "," << size * 8 << "," << (*activeProfiles)[trafficClass].deadlineMs
                   << "," << std::array<int,5>{5,2,3,4,1}[trafficClass] << "\n";

        socket->SendTo(
            packet, 0,
            InetSocketAddress(
                destination,
                std::array<uint16_t, 5>{9000, 9000, 9001, 9002, 9003}[trafficClass]));
    };

    // Edge server receives vehicle packets.
    // Emergency alerts are forwarded to followers.

    edgeSocket->SetRecvCallback(
        MakeCallback(+[](Ptr<Socket> socket)
        {
            Address from;

            while (auto packet = socket->RecvFrom(from))
            {
                if (packet->GetSize() < 8)
                {
                    continue;
                }

                uint8_t data[8];
                packet->CopyData(data, 8);

                uint64_t id = 0;

                for (uint32_t i = 0; i < 8; ++i)
                {
                    id |= uint64_t(data[i]) << (8*i);
                }

                auto it = packetInfo.find(id);

                if (it == packetInfo.end())
                {
                    continue;
                }

                auto meta = it->second;

                if (meta.trafficClass == 0)
                {
                    // Relay EBA to the three followers.

                    for (uint32_t receiver = 1;
                         receiver <= 3; ++receiver)
                    {
                        uint64_t relayId = ++nextPacketId;

                        packetInfo[relayId] = {
                            0, meta.sender, receiver,
                            meta.createdNs
                        };

                        std::vector<uint8_t> payload(
                            250, 0);

                        for (uint32_t i = 0; i < 8; ++i)
                        {
                            payload[i] =
                                (relayId >> (8*i)) & 0xff;
                        }

                        relaySocket->SendTo(
                            Create<Packet>(
                                payload.data(), 250),
                            0,
                            InetSocketAddress(
                                (*activeIps)[receiver],
                                9000));
                    }

                    packetInfo.erase(id);
                    continue;
                }

                double delay =
                    (Simulator::Now().GetNanoSeconds()
                     - meta.createdNs) / 1e6;

                auto& s =
                    (*resultStats)[meta.trafficClass];

                auto& profile =
                    (*activeProfiles)[meta.trafficClass];

                s.received++;
                s.delaySum += delay;

                bool onTime =
                    delay <= profile.deadlineMs;

                if (onTime)
                    s.onTime++;
                else
                    s.late++;

                packetLog
                    << id << "," << profile.name << ","
                    << meta.sender << ",EDGE,"
                    << meta.createdNs / 1e6 << ","
                    << Simulator::Now().GetSeconds()*1000
                    << "," << delay << ","
                    << profile.deadlineMs << ","
                    << (onTime ? "ON_TIME" : "LATE")
                    << "\n";

                packetInfo.erase(id);
            }
        }));

    
    std::vector<Ptr<Socket>> additionalEdgeSockets;
    for (uint16_t port = 9001; port <= 9003; ++port)
    {
    auto bulkSocket = Socket::CreateSocket(
        remoteHost, UdpSocketFactory::GetTypeId());
    additionalEdgeSockets.push_back(bulkSocket);

    NS_ABORT_MSG_IF(
        bulkSocket->Bind(InetSocketAddress(
            Ipv4Address::GetAny(), port)) != 0,
        "Bulk socket bind failed");

    bulkSocket->SetRecvCallback(
        MakeCallback(+[](Ptr<Socket> socket)
        {
            Address from;

            while (auto packet = socket->RecvFrom(from))
            {
                if (packet->GetSize() < 8)
                    continue;

                uint8_t data[8];
                packet->CopyData(data, 8);

                uint64_t id = 0;

                for (uint32_t i = 0; i < 8; ++i)
                    id |= uint64_t(data[i]) << (8*i);

                auto it = packetInfo.find(id);

                if (it == packetInfo.end())
                    continue;

                auto meta = it->second;

                double delay =
                    (Simulator::Now().GetNanoSeconds()
                     - meta.createdNs) / 1e6;

                auto& s =
                    (*resultStats)[meta.trafficClass];

                auto& profile =
                    (*activeProfiles)[meta.trafficClass];

                s.received++;
                s.delaySum += delay;

                bool onTime =
                    delay <= profile.deadlineMs;

                if (onTime)
                    s.onTime++;
                else
                    s.late++;

                packetLog
                    << id << "," << profile.name << ","
                    << meta.sender << ",EDGE,"
                    << meta.createdNs / 1e6 << ","
                    << Simulator::Now().GetSeconds()*1000
                    << "," << delay << ","
                    << profile.deadlineMs << ","
                    << (onTime ? "ON_TIME" : "LATE")
                    << "\n";

                packetInfo.erase(id);
            }
        }));

    }
    std::cout << "Four logical V2X QoS flows configured (static)"
              << std::endl;

// Following vehicles receive emergency alerts.

    for (auto socket : vehicleSockets)
    {
        socket->SetRecvCallback(
            MakeCallback(+[](Ptr<Socket> socket)
            {
                Address from;

                while (auto packet = socket->RecvFrom(from))
                {
                    if (packet->GetSize() < 8)
                        continue;

                    uint8_t data[8];
                    packet->CopyData(data, 8);

                    uint64_t id = 0;

                    for (uint32_t i = 0; i < 8; ++i)
                    {
                        id |= uint64_t(data[i]) << (8*i);
                    }

                    auto it = packetInfo.find(id);

                    if (it == packetInfo.end())
                        continue;

                    auto meta = it->second;

                    double delay =
                        (Simulator::Now().GetNanoSeconds()
                         - meta.createdNs) / 1e6;

                    auto& s = (*resultStats)[0];

                    s.received++;
                    s.delaySum += delay;

                    bool onTime = delay <= 3.0;

                    if (onTime)
                        s.onTime++;
                    else
                        s.late++;

                    std::cout
                        << "EBA received by UE "
                        << meta.receiver
                        << " | Delay: " << delay
                        << " ms | "
                        << (onTime ? "ON TIME" : "LATE")
                        << std::endl;

                    packetLog
                        << id << ",EBA,"
                        << meta.sender << ","
                        << meta.receiver << ","
                        << meta.createdNs / 1e6 << ","
                        << Simulator::Now().GetSeconds()*1000
                        << "," << delay << ",3,"
                        << (onTime ? "ON_TIME" : "LATE")
                        << "\n";

                    packetInfo.erase(id);
                }
            }));
    }

    // Generate periodic V2X traffic.
    // Allow one second for network initialization.
    // Stop generation before the simulation ends.

    double trafficEnd = simTime.GetSeconds() - 1.0;

    for (uint32_t v = 0; v < 7; ++v)
    {
        for (uint32_t c = 1; c < 5; ++c)
        {
            double interval =
                profiles[c].intervalMs / 1000.0;

            for (double t = 1.0 + v * 0.001;
                 t < trafficEnd; t += interval)
            {
                Simulator::Schedule(
                    Seconds(t),
                    sendPacket,
                    vehicleSockets[v],
                    remoteHostIpv4Address,
                    c, v, uint32_t(999));
            }
        }
    }

    // Generate five EBA messages at the recorded
    // emergency braking event at 12 seconds.

    if (trafficEnd > 12.1)
    {
        for (uint32_t i = 0; i < 5; ++i)
        {
            Simulator::Schedule(
                Seconds(12.0 + i * 0.001),
                sendPacket,
                vehicleSockets[0],
                remoteHostIpv4Address,
                uint32_t(0),
                uint32_t(0),
                uint32_t(999));
        }
    }

    std::cout << "\nNEURO-SLICE V2X NETWORK\n";
    std::cout << "Vehicles: 7\n";
    std::cout << "Traffic classes: 5\n";
    std::cout << "Emergency event: 12 seconds\n";
    std::cout << "Starting V2X communication...\n";



    // enable the traces provided by the nr module
    // nrHelper->EnableTraces();

    FlowMonitorHelper flowmonHelper;
    NodeContainer endpointNodes;
    endpointNodes.Add(remoteHost);
    endpointNodes.Add(gridScenario.GetUserTerminals());

    Ptr<ns3::FlowMonitor> monitor = flowmonHelper.Install(endpointNodes);
    monitor->SetAttribute("DelayBinWidth", DoubleValue(0.001));
    monitor->SetAttribute("JitterBinWidth", DoubleValue(0.001));
    monitor->SetAttribute("PacketSizeBinWidth", DoubleValue(20));

    // Replay allocation schedule. Four separate equal-size carriers; aggregate
    // enabled data RBG budget equals 1.6 carriers, held constant across policies.
    std::array<Ptr<NeuroSliceScheduler>, 4> sched;
    for (uint32_t b = 0; b < 4; ++b)
    {
        sched[b] = DynamicCast<NeuroSliceScheduler>(NrHelper::GetScheduler(gnbNetDev.Get(0), b));
        NS_ABORT_MSG_IF(!sched[b], "Scheduler cast failed");
    }
    std::ofstream maskLog("neuro-data/dynamic_" + policy + "_masks.csv");
    NS_ABORT_MSG_IF(!maskLog, "Cannot open mask log");
    maskLog << "timestamp_ms,safety_rbg,perception_rbg,cooperative_rbg,mapping_rbg,total_enabled_rbg,rbg_per_carrier\n";
    auto apply = [&, sched](std::array<double,4> shares) {
        const int width = sched[0]->Width();
        NS_ABORT_MSG_IF(width < 10, "Invalid scheduler RBG width");
        const int budget = static_cast<int>(std::floor(1.6 * width));
        std::array<int,4> counts{};
        std::array<double,4> frac{};
        int used = 0;
        for (size_t i=0; i<4; ++i)
        {
            NS_ABORT_MSG_IF(sched[i]->Width() != width, "Unequal carrier RBG counts");
            double exact = shares[i] * budget;
            counts[i] = static_cast<int>(std::floor(exact));
            frac[i] = exact - counts[i];
            used += counts[i];
        }
        while (used < budget)
        {
            auto i = std::max_element(frac.begin(), frac.end()) - frac.begin();
            ++counts[i]; ++used; frac[i] = -1;
        }
        for (size_t i=0; i<4; ++i)
        {
            NS_ABORT_MSG_IF(counts[i] < 1 || counts[i] > width, "Invalid mask count");
            std::vector<bool> mask(width, false);
            std::fill_n(mask.begin(), counts[i], true);
            sched[i]->SetUlNotchedRbgMask(mask);
            sched[i]->SetDlNotchedRbgMask(mask);
        }
        maskLog << Simulator::Now().GetMilliSeconds();
        for (int n : counts) maskLog << ',' << n;
        maskLog << ',' << budget << ',' << width << '\n';
    };
    std::ifstream actions("neuro-data/four_slice_" + policy + "_actions.csv");
    NS_ABORT_MSG_IF(!actions, "Allocation schedule missing");
    std::string row;
    std::getline(actions, row);
    int last = -1;
    Simulator::Schedule(MilliSeconds(500), [apply]() { apply({.25,.25,.25,.25}); });
    while (std::getline(actions,row))
    {
        if (row.empty()) continue;
        std::stringstream stream(row);
        std::vector<std::string> fields;
        std::string field;
        while (std::getline(stream,field,',')) fields.push_back(field);
        NS_ABORT_MSG_IF(fields.size()!=11, "Invalid allocation CSV row");
        int t=static_cast<int>(std::stod(fields[0]));
        NS_ABORT_MSG_IF(t<=last || t<1000, "Invalid allocation timestamp");
        last=t;
        std::array<double,4> shares{};
        for (size_t i=0;i<4;++i) shares[i]=std::stod(fields[7+i]);
        NS_ABORT_MSG_IF(std::abs(std::accumulate(shares.begin(),shares.end(),0.0)-1.0)>1e-6, "Shares do not sum to one");
        for (double v:shares) NS_ABORT_MSG_IF(!std::isfinite(v)||v<.149||v>.551, "Unsupported share");
        if (MilliSeconds(t)<simTime) Simulator::Schedule(MilliSeconds(t), [apply,shares]() { apply(shares); });
    }
    NS_ABORT_MSG_IF(last<1000, "Empty allocation schedule");
    Simulator::Stop(simTime);
    Simulator::Run();

    std::cout << "\n===== NEURO-SLICE RESULTS =====\n";

    for (uint32_t c = 0; c < profiles.size(); ++c)
    {
        auto& s = v2xStats[c];

        // Each original EBA has three intended recipients.
        uint64_t expected = (c == 0)
            ? s.sent * 3 : s.sent;

        uint64_t missed =
            expected >= s.onTime
            ? expected - s.onTime : 0;

        std::cout << "\nTraffic: "
                  << profiles[c].name << "\n";

        std::cout << "Expected deliveries: "
                  << expected << "\n";

        std::cout << "Received: "
                  << s.received << "\n";

        std::cout << "On time: "
                  << s.onTime << "\n";

        std::cout << "Late: "
                  << s.late << "\n";

        std::cout << "Not received: "
                  << (expected >= s.received
                      ? expected - s.received : 0)
                  << "\n";

        std::cout << "Deadline misses: "
                  << missed << "\n";

        std::cout << "Miss rate: "
                  << (expected
                      ? 100.0 * missed / expected : 0)
                  << "%\n";

        std::cout << "Mean received delay: "
                  << (s.received
                      ? s.delaySum / s.received : 0)
                  << " ms\n";
    }

    offeredLog.close();
    packetLog.close();

    std::cout << "\nResults saved to "
              << "neuro-data/dynamic_" << policy << "_received.csv\n";



    /*
     * To check what was installed in the memory, i.e., BWPs of gNB Device, and its configuration.
     * Example is: Node 1 -> Device 0 -> BandwidthPartMap -> {0,1} BWPs -> NrGnbPhy -> Numerology,
    GtkConfigStore config;
    config.ConfigureAttributes ();
    */

    // Print per-flow statistics
    monitor->CheckForLostPackets();
    Ptr<Ipv4FlowClassifier> classifier =
        DynamicCast<Ipv4FlowClassifier>(flowmonHelper.GetClassifier());
    FlowMonitor::FlowStatsContainer stats = monitor->GetFlowStats();

    double averageFlowThroughput = 0.0;
    double averageFlowDelay = 0.0;

    std::ofstream outFile;
    std::string filename = outputDir + "/" + simTag;
    outFile.open(filename.c_str(), std::ofstream::out | std::ofstream::trunc);
    if (!outFile.is_open())
    {
        std::cerr << "Can't open file " << filename << std::endl;
        return 1;
    }

    outFile.setf(std::ios_base::fixed);

    double flowDuration = (simTime - udpAppStartTime).GetSeconds();
    for (auto i = stats.begin(); i != stats.end(); ++i)
    {
        Ipv4FlowClassifier::FiveTuple t = classifier->FindFlow(i->first);
        std::stringstream protoStream;
        protoStream << (uint16_t)t.protocol;
        if (t.protocol == 6)
        {
            protoStream.str("TCP");
        }
        if (t.protocol == 17)
        {
            protoStream.str("UDP");
        }
        outFile << "Flow " << i->first << " (" << t.sourceAddress << ":" << t.sourcePort << " -> "
                << t.destinationAddress << ":" << t.destinationPort << ") proto "
                << protoStream.str() << "\n";
        outFile << "  Tx Packets: " << i->second.txPackets << "\n";
        outFile << "  Tx Bytes:   " << i->second.txBytes << "\n";
        outFile << "  TxOffered:  " << i->second.txBytes * 8.0 / flowDuration / 1000.0 / 1000.0
                << " Mbps\n";
        outFile << "  Rx Bytes:   " << i->second.rxBytes << "\n";
        if (i->second.rxPackets > 0)
        {
            // Measure the duration of the flow from receiver's perspective
            averageFlowThroughput += i->second.rxBytes * 8.0 / flowDuration / 1000 / 1000;
            averageFlowDelay += 1000 * i->second.delaySum.GetSeconds() / i->second.rxPackets;

            outFile << "  Throughput: " << i->second.rxBytes * 8.0 / flowDuration / 1000 / 1000
                    << " Mbps\n";
            outFile << "  Mean delay:  "
                    << 1000 * i->second.delaySum.GetSeconds() / i->second.rxPackets << " ms\n";
            // outFile << "  Mean upt:  " << i->second.uptSum / i->second.rxPackets / 1000/1000 << "
            // Mbps \n";
            outFile << "  Mean jitter:  "
                    << 1000 * i->second.jitterSum.GetSeconds() / i->second.rxPackets << " ms\n";
        }
        else
        {
            outFile << "  Throughput:  0 Mbps\n";
            outFile << "  Mean delay:  0 ms\n";
            outFile << "  Mean jitter: 0 ms\n";
        }
        outFile << "  Rx Packets: " << i->second.rxPackets << "\n";
    }

    double meanFlowThroughput = averageFlowThroughput / stats.size();
    double meanFlowDelay = averageFlowDelay / stats.size();

    outFile << "\n\n  Mean flow throughput: " << meanFlowThroughput << "\n";
    outFile << "  Mean flow delay: " << meanFlowDelay << "\n";

    outFile.close();

    std::ifstream f(filename.c_str());

    if (f.is_open())
    {
        std::cout << f.rdbuf();
    }

    Simulator::Destroy();

    if (argc == 0)
    {
        double toleranceMeanFlowThroughput = 0.0001 * 56.258560;
        double toleranceMeanFlowDelay = 0.0001 * 0.553292;

        if (meanFlowThroughput >= 56.258560 - toleranceMeanFlowThroughput &&
            meanFlowThroughput <= 56.258560 + toleranceMeanFlowThroughput &&
            meanFlowDelay >= 0.553292 - toleranceMeanFlowDelay &&
            meanFlowDelay <= 0.553292 + toleranceMeanFlowDelay)
        {
            return EXIT_SUCCESS;
        }
        else
        {
            return EXIT_FAILURE;
        }
    }
    else if (argc == 1 and ueNumPergNb == 9) // called from examples-to-run.py with these parameters
    {
        double toleranceMeanFlowThroughput = 0.0001 * 47.858536;
        double toleranceMeanFlowDelay = 0.0001 * 10.504189;

        if (meanFlowThroughput >= 47.858536 - toleranceMeanFlowThroughput &&
            meanFlowThroughput <= 47.858536 + toleranceMeanFlowThroughput &&
            meanFlowDelay >= 10.504189 - toleranceMeanFlowDelay &&
            meanFlowDelay <= 10.504189 + toleranceMeanFlowDelay)
        {
            return EXIT_SUCCESS;
        }
        else
        {
            return EXIT_FAILURE;
        }
    }
    else
    {
        return EXIT_SUCCESS; // we dont check other parameters configurations at the moment
    }
}
