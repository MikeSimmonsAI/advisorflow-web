import { BrowserRouter, Routes, Route, Navigate, useParams, useNavigate, useLocation } from 'react-router-dom'
import { Suspense, useEffect, useState } from 'react'
import { lazyPage } from './utils/lazyPage'
import { isVoltHost, isCoverageHost } from './utils/voltDomain'
import PageBoundary from './components/PageBoundary'
import Layout from './components/Layout'
import DemoBanner from './components/DemoBanner'
import StagingBanner from './components/StagingBanner'
import ContextBanner from './components/ContextBanner'
import DemoConsole from './pages/DemoConsole'
import Login from './pages/Login'
import GoogleSignInComplete from './pages/GoogleSignInComplete'
import TeamPrices from './pages/TeamPrices'
import { SalesDealBuilder, ExecutiveDealBuilder } from './pages/DealBuilders'
import DealQuote from './pages/sales/DealQuote'
import DemoRequests from './pages/sales/DemoRequests'
import PricingPlans from './pages/sales/PricingPlans'
import MyTeam from './pages/sales/MyTeam'
import SalesOnboarding from './pages/SalesOnboarding'
import Onboarding from './pages/Onboarding'
// Public customer-facing surfaces. DealRoom is the Checkpoint 4 sales deal
// room; PortalAccess/PortalViewer are the pre-existing customer portal pages
// that were built but never routed until now.
import DealRoom from './pages/portal/DealRoom'
import PortalAccess from './pages/portal/PortalAccess'
import DemoSite from './pages/portal/DemoSite'
import GrantedPreview from './pages/program/GrantedPreview'
import PortalViewer from './pages/portal/PortalViewer'
import SignDocument from './pages/portal/SignDocument'
import PermissionPage from './pages/PermissionPage'
// AdvisorFlow LAUNCH ENGINE — the customer's Launch Pad. A platform
// capability, worn by whichever white-label brand owns the customer
// relationship (EvoSys Pro today, BookaBoost next). STAGE 1 IS A UI PROTOTYPE:
// LaunchPad is a leaf that imports nothing from api/, auth/ or context/, makes
// no request and touches no storage, so it cannot alter authorization
// behaviour anywhere. Whether Stage 2 puts an invitation token in front of it
// is a Stage 2 decision and nothing here presumes an answer.
import LaunchPad from './pages/launch/LaunchPad'
import LaunchBoundary from './pages/launch/LaunchBoundary'
// CUSTOM COMMERCIAL AGREEMENTS. Two screens, two payloads, and deliberately
// not one screen with a permission flag: `/commercial` renders the customer's
// own plain-language view of their arrangement, and the console renders the
// internal one. The customer's page cannot leak a percentage because the
// response it reads does not contain one.
import MyCommercial from './pages/commercial/MyCommercial'
import CommercialConsole from './pages/commercial/CommercialConsole'
// Family-facing pages on the organization's own branded domain. The
// public-identity resolver emits https://<branded-host>/book/:token and
// /survey/:token; without these two routes those links 404.
import BookingPage from './pages/public/BookingPage'
import VisitSurvey from './pages/public/VisitSurvey'
import WalkthroughPage from './pages/public/WalkthroughPage'
import SurveyPage from './pages/public/SurveyPage'
import AppointmentConfirmPage from './pages/public/AppointmentConfirmPage'
// Wholesale Phase 5. The only two wholesale screens an outsider ever sees.
// Public by design: the token in the URL is the whole authorisation, and the
// server decides what is on the page — see wholesale_publication.py.
import InvestorRoom from './pages/public/InvestorRoom'
import SellerTransaction from './pages/public/SellerTransaction'
// The app's own notice surface. Wraps the router so any page can raise a
// notice without blocking the tab the way window.alert() does.
import { ToastProvider } from './components/Toast'
import CadenceTemplates from './pages/CadenceTemplates'
import OrgSettings from './pages/OrgSettings'
import ChangePassword from './pages/ChangePassword'
import Overview from './pages/Overview'
import Leads from './pages/Leads'
import LeadDetail from './pages/LeadDetail'
import Replies from './pages/Replies'
import ConversationQueue from './pages/ConversationQueue'
import Cadence from './pages/Cadence'
import EmailQueue from './pages/EmailQueue'
import Activity from './pages/Activity'
import Appointments from './pages/Appointments'
// ONE PAGE FOR EVERY CONFIGURED WORKFLOW SCREEN. The key in the URL names a
// view the server resolved from this workspace's own configuration, so a
// vertical's screens cost a row rather than a route each. See
// app/services/workspace_views.py.
import WorkspaceView from './pages/WorkspaceView'
import WorkQueue from './pages/WorkQueue'
import ProgramAccessPortal from './pages/program/ProgramAccessPortal'
import { openProgramItem } from './pages/program/programDestinations'
import { launcherOrigin } from './pages/program/launcherOrigin'
import { BookaBoostProgramAccessState } from './pages/program/BookaBoostProgramAccess'
import { hostTheme } from './theme'
import AutoSendQueue from './pages/AutoSendQueue'
import Reports from './pages/Reports'
import CampaignBuilder from './pages/CampaignBuilder'
import Admin from './pages/Admin'
import Users from './pages/Users'
import UserDetail from './pages/UserDetail'
import Compliance from './pages/Compliance'
import AuditLog from './pages/AuditLog'
import SystemHealth from './pages/SystemHealth'
import LeadCleanup from './pages/LeadCleanup'
import Settings from './pages/Settings'
import Templates from './pages/Templates'
// Client Proposal Portal — the TENANT proposal surface. Proposals.jsx and
// ProposalEditor.jsx were built and shipped but never routed, so /proposals
// and /proposals/:proposalId fell through to the catch-all. Both pages call
// the existing /proposals/* admin API in app/routers/proposal_router.py.
// That family is deliberately NOT the same as /sales/proposals/* in
// sales_proposal_router.py, which is opportunity-scoped, versioned and
// priced, and keeps its own page (TeamProposals) in the Sales Workspace.
import Proposals from './pages/Proposals'
import ProposalEditor from './pages/ProposalEditor'
import ProvisionClient from './pages/ProvisionClient'
import Pipeline from './pages/Pipeline'
import RateRequests from './pages/vertical/RateRequests'
import FollowUpQueues, { RenewalsQueues } from './pages/energy/FollowUpQueues'
import MoveConcierge from './pages/energy/MoveConcierge'
import Suppliers from './pages/energy/Suppliers'
import MobileApp from './mobile/routes'
// EvoSys Pro team app (Eagle Says mobile prototype): Programs, Chat, Time, Account.
const TeamApp = lazyPage(() => import('./teamapp/TeamApp'))
// WHOLESALE REAL ESTATE. Five screens behind one feature key. `feature` on the
// routes below is what stops a workspace without the module walking into the
// server's 402 — the entitlement itself is enforced on every one of those
// endpoints, exactly as entitlements.py insists it must be.
const ProgramCenter = lazyPage(() => import('./pages/program/ProgramCenter'))
const SciImport = lazyPage(() => import('./pages/program/sci/SciImport'))
// SCI Live IS the phone command center (Oct 15: updated in place). The old
// /program/command address redirects here; there is one SCI Live screen.
const ProgramLive = lazyPage(() => import('./pages/program/command/Command'))
// EvoSys Pro Roofing: its own shell (/program/roofing/*) and public page (/roofing).
const RoofingShell = lazyPage(() => import('./pages/roofing/RoofingShell'))
// Private Buyer Deal Room (#415): invited investors only; its own login and token slot.
const InvestorPortal = lazyPage(() => import('./pages/investor/InvestorPortal'))
// VOLT Marketing (#535): public applicant portal + rep dashboard, and staff operations.
const VoltPortal = lazyPage(() => import('./pages/volt/VoltPortal'))
const VoltOps = lazyPage(() => import('./pages/volt/VoltOps'))
// CLIENT GROWTH: platform discovery workspace, its God Mode page, and the prospect's private form.
const ClientGrowthWorkspace = lazyPage(() => import('./pages/clientGrowth/ClientGrowthWorkspace'))
const GodClientGrowth = lazyPage(() => import('./pages/clientGrowth/GodClientGrowth'))
const GrowthQuestionnaire = lazyPage(() => import('./pages/clientGrowth/GrowthQuestionnaire'))
const GrowthQuestionnairePreview = lazyPage(() => import('./pages/clientGrowth/GrowthQuestionnaire').then(m => ({ default: m.GrowthQuestionnairePreview })))
const ConsumerLeadsWorkspace = lazyPage(() => import('./pages/volt/ConsumerLeadsWorkspace'))
const ConsumerSite = lazyPage(() => import('./pages/volt/ConsumerSite'))
const ConsumerPrivacy = lazyPage(() => import('./pages/volt/ConsumerSite').then((m) => ({ default: m.ConsumerPrivacy })))
const VoltDevConnect = lazyPage(() => import('./pages/volt/VoltDevConnect'))
const VoltOptOut = lazyPage(() => import('./pages/volt/VoltApplicants').then((m) => ({ default: m.VoltOptOut })))
const RoofingMission = lazyPage(() => import('./pages/roofing/MissionControl'))
const RoofingQueue = lazyPage(() => import('./pages/roofing/WorkQueue'))
const RoofingConversations = lazyPage(() => import('./pages/roofing/Conversations'))
const RoofingInspections = lazyPage(() => import('./pages/roofing/Inspections'))
const RoofingInspectionWorkspace = lazyPage(() => import('./pages/roofing/InspectionWorkspace'))
const RoofingInspectionReport = lazyPage(() => import('./pages/roofing/InspectionReport'))
const RoofingPerformance = lazyPage(() => import('./pages/roofing/Performance'))
const RoofingPipeline = lazyPage(() => import('./pages/roofing/Pipeline'))
const RoofingLeads = lazyPage(() => import('./pages/roofing/LeadsData'))
const RoofingHomeowner = lazyPage(() => import('./pages/roofing/Homeowner'))
const RoofingSettings = lazyPage(() => import('./pages/roofing/Settings'))
const RoofingLanding = lazyPage(() => import('./pages/roofing/RoofingLanding'))
const RoofingDemo = lazyPage(() => import('./pages/roofing/demo/DemoApp'))
// EvoSys Gold & Jewelry: its own shell (/program/jewelry/*), gated by `jewelry_program` server-side.
const JewelryShell = lazyPage(() => import('./pages/jewelry/JewelryShell'))
const JewelryDashboard = lazyPage(() => import('./pages/jewelry/Dashboard'))
const JewelryCustomers = lazyPage(() => import('./pages/jewelry/Customers'))
const JewelryCustomer = lazyPage(() => import('./pages/jewelry/CustomerDetail'))
const JewelryAppointments = lazyPage(() => import('./pages/jewelry/Appointments'))
const JewelryCampaigns = lazyPage(() => import('./pages/jewelry/Campaigns'))
const JewelryInventory = lazyPage(() => import('./pages/jewelry/Inventory'))
const JewelryReports = lazyPage(() => import('./pages/jewelry/Reports'))
const JewelryReceptionist = lazyPage(() => import('./pages/jewelry/Receptionist'))
const JewelrySettings = lazyPage(() => import('./pages/jewelry/Settings'))
// Insurance retention workspace (Issue #499): /program/insurance/*.
const InsuranceShell = lazyPage(() => import('./pages/insurance/InsuranceShell'))
const insPage = name => lazyPage(() => import('./pages/insurance/InsurancePages').then(m => ({ default: m[name] })))
// Team access, role dashboards, My Settings, invitation acceptance (Issue #523).
const insAccess = name => lazyPage(() => import('./pages/insurance/InsuranceAccess').then(m => ({ default: m[name] })))
const InsDashboard = insAccess('DashboardPage')
const InsTeamAccess = insAccess('TeamAccessPage')
const InsMySettings = insAccess('MySettingsPage')
const InsAcceptInvite = insAccess('AcceptInvitePage')
const InsRenewals = insPage('RenewalsPage')
const InsClients = insPage('ClientsPage')
const InsConversations = insPage('ConversationsPage')
const InsAppointments = insPage('AppointmentsPage')
const InsReports = insPage('ReportsPage')
const InsAutomation = insPage('AutomationPage')
const InsImport = insPage('ImportPage')
const InsSettings = insPage('SettingsPage')
// Restland BookIT (/program/restland-bookit/*): each advisor's own workspace + the owner's Command Center.
const RestlandBookit = lazyPage(() => import('./pages/restlandBookit/BookitApp'))
const RestlandAccess = lazyPage(() => import('./pages/restlandBookit/RestlandAccess'))
// EvoSys BookIt program (/program/evosys-sales/*): EvoSys's own sales team.
const EvsShell = lazyPage(() => import('./pages/evosysSales/EvoSysSales'))
const evsPage = name => lazyPage(() => import('./pages/evosysSales/EvoSysSales').then(m => ({ default: m[name] })))
const EvsLeads = evsPage('Leads')
const EvsLead = evsPage('Lead')
const EvsOutreach = evsPage('Outreach')
const EvsResults = evsPage('Results')
const EvsInbox = lazyPage(() => import('./pages/evosysSales/Inbox'))
const evsCalls = name => lazyPage(() => import('./pages/evosysSales/Calls').then(m => ({ default: m[name] })))
const EvsCallsList = evsCalls('CallsList')
const EvsCallsCalendar = evsCalls('CallsCalendar')
const EvsNewCall = evsCalls('NewCall')
const EvsCallDetail = evsCalls('CallDetail')
const EvsCallsSettings = evsCalls('CallsSettings')
// EvoSys Business Development (/program/evosys-business-development/*): the second
// version of the same program, on the same data, so both can be compared.
const BdShell = lazyPage(() => import('./pages/evosysBD/EvoSysBD'))
const bdPage = name => lazyPage(() => import('./pages/evosysBD/EvoSysBD').then(m => ({ default: m[name] })))
const BdToday = bdPage('Today')
const BdLeads = bdPage('Leads')
const BdLead = bdPage('Lead')
const BdConversations = bdPage('Conversations')
const BdOutreach = bdPage('Outreach')
const BdCampaign = bdPage('Campaign')
const BdAppointments = bdPage('Appointments')
const BdResults = bdPage('Results')
// Managed client acquisition (Issue #452): the client's portal (/program/acquisition/*).
const AcquisitionShell = lazyPage(() => import('./pages/acquisition/AcquisitionShell'))
const AcqHome = lazyPage(() => import('./pages/acquisition/ClientHome').then(m => ({ default: m.Home })))
const AcqSetup = lazyPage(() => import('./pages/acquisition/ClientSetup').then(m => ({ default: m.Setup })))
const AcqProspects = lazyPage(() => import('./pages/acquisition/ClientPages').then(m => ({ default: m.Prospects })))
const AcqProspect = lazyPage(() => import('./pages/acquisition/ClientPages').then(m => ({ default: m.Prospect })))
const AcqAppointments = lazyPage(() => import('./pages/acquisition/ClientPages').then(m => ({ default: m.Appointments })))
const AcqResults = lazyPage(() => import('./pages/acquisition/ClientPages').then(m => ({ default: m.Results })))
const AcqSettings = lazyPage(() => import('./pages/acquisition/ClientPages').then(m => ({ default: m.Settings })))
const AcqFeedback = lazyPage(() => import('./pages/acquisition/ClientPages').then(m => ({ default: m.Feedback })))
const AcqEstimates = lazyPage(() => import('./pages/acquisition/ClientPages').then(m => ({ default: m.Estimates })))
// Service Operations (#452/#506) - inside the same client portal, shown only when switched on.
const SvcOverview = lazyPage(() => import('./pages/acquisition/ServiceOps').then(m => ({ default: m.OpsOverview })))
const SvcCustomers = lazyPage(() => import('./pages/acquisition/ServiceOps').then(m => ({ default: m.OpsCustomers })))
const SvcJobs = lazyPage(() => import('./pages/acquisition/ServiceOps').then(m => ({ default: m.OpsJobs })))
const SvcJob = lazyPage(() => import('./pages/acquisition/ServiceOps').then(m => ({ default: m.OpsJob })))
const SvcSchedule = lazyPage(() => import('./pages/acquisition/ServiceOps').then(m => ({ default: m.OpsSchedule })))
const SvcTeam = lazyPage(() => import('./pages/acquisition/ServiceOps').then(m => ({ default: m.OpsTeam })))
const SvcHistory = lazyPage(() => import('./pages/acquisition/ServiceOps').then(m => ({ default: m.OpsHistory })))
const SvcInvoices = lazyPage(() => import('./pages/acquisition/ServiceOps').then(m => ({ default: m.OpsInvoices })))
const SvcWorkerHome = lazyPage(() => import('./pages/acquisition/WorkerApp').then(m => ({ default: m.WorkerHome })))
const SvcWorkerJob = lazyPage(() => import('./pages/acquisition/WorkerApp').then(m => ({ default: m.WorkerJob })))
const SvcBuyer = lazyPage(() => import('./pages/acquisition/WorkerApp').then(m => ({ default: m.BuyerPortal })))
// Acquisition Control Center (/acquisition-ops/*): God, or a granted operator - never God Mode itself.
const AcqOps = lazyPage(() => import('./pages/acquisition/AcquisitionOps'))
const AcqOpsHome = lazyPage(() => import('./pages/acquisition/AcquisitionOps').then(m => ({ default: m.ControlCenter })))
const AcqOpsProspects = lazyPage(() => import('./pages/acquisition/AcquisitionOps').then(m => ({ default: m.Prospects })))
const AcqOpsAppointments = lazyPage(() => import('./pages/acquisition/AcquisitionOps').then(m => ({ default: m.OpsAppointments })))
const AcqOpsPipeline = lazyPage(() => import('./pages/acquisition/AcquisitionOps').then(m => ({ default: m.Pipeline })))
const AcqOpsHealth = lazyPage(() => import('./pages/acquisition/AcquisitionOps').then(m => ({ default: m.Health })))
const AcqOpsSettings = lazyPage(() => import('./pages/acquisition/AcquisitionOps').then(m => ({ default: m.OpsSettings })))
const AcqOpsDiscovery = lazyPage(() => import('./pages/acquisition/AcquisitionOps').then(m => ({ default: m.Discovery })))
const AcqOpsOnboarding = lazyPage(() => import('./pages/acquisition/AcquisitionOps').then(m => ({ default: m.OpsOnboarding })))
// #470 Stage B: God-only import into the master service-prospect pool (rendered in the Ops shell).
const PlatformPoolImport = lazyPage(() => import('./pages/intake/PlatformPoolImport'))
const ImportDestinations = lazyPage(() => import('./pages/intake/ImportDestinations'))
const BusinessImport = lazyPage(() => import('./pages/intake/BusinessImport'))
const AcqOpsMaster = lazyPage(() => import('./pages/acquisition/HubPages').then(m => ({ default: m.MasterPoolPage })))
const AcqOpsResearch = lazyPage(() => import('./pages/acquisition/HubPages').then(m => ({ default: m.ResearchPage })))
const AcqOpsAssign = lazyPage(() => import('./pages/acquisition/HubPages').then(m => ({ default: m.AssignmentsPage })))
const AcqOpsServiceOps = lazyPage(() => import('./pages/acquisition/ServiceOpsAdmin').then(m => ({ default: m.ServiceOpsAdmin })))
const AcqOpsClients = lazyPage(() => import('./pages/acquisition/HubPages').then(m => ({ default: m.ClientDirectory })))
const AcqOpsReporting = lazyPage(() => import('./pages/acquisition/HubPages').then(m => ({ default: m.Reporting })))
const AcqOpsActivity = lazyPage(() => import('./pages/acquisition/HubPages').then(m => ({ default: m.Activity })))
const AcqOpsOutreach = lazyPage(() => import('./pages/acquisition/HubPages').then(m => ({ default: m.OutreachPage })))
const AcqOpsCalendar = lazyPage(() => import('./pages/acquisition/AcquisitionOps').then(m => ({ default: m.CalendarSetup })))
const AcqOpsFollowUps = lazyPage(() => import('./pages/acquisition/HubPages').then(m => ({ default: m.FollowUpsPage })))
const AcqOpsResponses = lazyPage(() => import('./pages/acquisition/HubPages').then(m => ({ default: m.ResponsesPage })))
const AcqOpsHarvey = lazyPage(() => import('./pages/acquisition/HarveyPage'))
const AcqOpsSoon = lazyPage(() => import('./pages/acquisition/AcquisitionOps').then(m => ({ default: m.Soon })))
const WholesaleCommand = lazyPage(() => import('./pages/wholesale/WholesaleCommand'))
const DealOperationsClosing = lazyPage(() => import('./pages/wholesale/WholesaleCommand').then(m => ({ default: m.DealOperationsClosing })))
const DealOperationsDispositions = lazyPage(() => import('./pages/wholesale/WholesaleCommand').then(m => ({ default: m.DealOperationsDispositions })))
const WholesaleProperties = lazyPage(() => import('./pages/wholesale/WholesaleProperties'))
const WholesaleDeal = lazyPage(() => import('./pages/wholesale/WholesaleDeal'))
const DealRoomManage = lazyPage(() => import('./pages/wholesale/dealroom/DealRoom'))
const BuyBoxesPage = lazyPage(() => import('./pages/wholesale/dealroom/BuyBoxes'))
const WholesaleBuyers = lazyPage(() => import('./pages/wholesale/WholesaleBuyers'))
const WholesaleExceptions = lazyPage(() => import('./pages/wholesale/WholesaleExceptions'))
const CallbackCenter = lazyPage(() => import('./pages/wholesale/ops/CallbackCenter'))
const WholesaleTeam = lazyPage(() => import('./pages/wholesale/team/WholesaleTeam'))
const WholesaleAppointments = lazyPage(() => import('./pages/wholesale/appts/WholesaleAppointments'))
const WholesaleTeamBoard = lazyPage(() => import('./pages/wholesale/appts/TeamBoard'))
const WholesaleCanvass = lazyPage(() => import('./pages/wholesale/appts/Canvass'))
const WholesaleCalculator = lazyPage(() => import('./pages/wholesale/calc/WholesaleCalculator'))
const PilotControls = lazyPage(() => import('./pages/wholesale/ops/PilotControls'))
const WholesaleFundingPartners = lazyPage(() => import('./pages/wholesale/WholesaleFundingPartners'))
const WholesaleSettings = lazyPage(() => import('./pages/wholesale/WholesaleSettings'))
// MAX LIFE COMMAND (insurance agency). Every screen behind `insurance_agency`.
import {
  AgencyCommandCenter, AgencyOpportunityCenter, AgencyProspects, AgencyProspectDetail,
  AgencyDistribution, AgencyAppointments, AgencyApplications, AgencyApplicationDetail,
  AgencyPolicies, AgencyRecruiting, AgencyAgents, AgencyIntelligence,
  AgencyConversations, AgencyHomeGate,
} from './pages/agency'
// Wholesale Phase 7 — EvoSense acquisition engine. Same feature key.
const EvoCommand = lazyPage(() => import('./pages/wholesale/evosense/EvoCommand'))
const EvoInbox = lazyPage(() => import('./pages/wholesale/evosense/EvoInbox'))
const PortfolioList = lazyPage(() => import('./pages/wholesale/portfolio/Portfolios').then(m => ({ default: m.PortfolioList })))
const PortfolioDetail = lazyPage(() => import('./pages/wholesale/portfolio/Portfolios').then(m => ({ default: m.PortfolioDetail })))
const OpportunityRadar = lazyPage(() => import('./pages/wholesale/evosense/OpportunityRadar'))
const LandPartners = lazyPage(() => import('./pages/wholesale/olp/LandPartners'))
const FarmRanch = lazyPage(() => import('./pages/wholesale/olp/FarmRanch'))
const EvoProperty = lazyPage(() => import('./pages/wholesale/evosense/EvoProperty'))
const EvoStrategies = lazyPage(() => import('./pages/wholesale/evosense/EvoStrategies').then(m => ({ default: m.EvoStrategies })))
const EvoStrategyBuilder = lazyPage(() => import('./pages/wholesale/evosense/EvoStrategies').then(m => ({ default: m.EvoStrategyBuilder })))
const EvoControls = lazyPage(() => import('./pages/wholesale/evosense/EvoControls'))
const EvoCohort = lazyPage(() => import('./pages/wholesale/evosense/EvoCohort'))
const ForeclosureCenter = lazyPage(() => import('./pages/wholesale/evosense/ForeclosureCenter'))
const WholesaleGroupHub = lazyPage(() => import('./pages/wholesale/hub/GroupHub'))
const EvoActivity = lazyPage(() => import('./pages/wholesale/evosense/EvoActivity'))
import AIHub from './pages/AIHub'
import Availability from './pages/Availability'
import { Unauthorized, NotFound, VerificationUnavailable } from './pages/AccessState'
import { decideSciDoor, shouldLandInSci, SCI_ORG_NAME } from './auth/sciDoor'
import { experienceRedirect, programEntry } from './auth/programExperience'
import { workspaceProgramDestination, productWorkspaceDestination } from './auth/workspaceProgramDoor'
import CRMIntegration from './pages/CRMIntegration'
import CRM from './pages/CRM'
import TierDefinitions from './pages/TierDefinitions'
import DLCRegistration from './pages/DLCRegistration'
import FiberLeadCapture from './pages/FiberLeadCapture'
import OrgManager from './pages/OrgManager'
import ReEngagement from './pages/ReEngagement'
import SetupIntegrations from './pages/SetupIntegrations'
const GodCommandCenter = lazyPage(() => import('./pages/GodCommandCenter'))
const Jarvis = lazyPage(() => import('./pages/Jarvis'))
import Billing from './pages/Billing'
const GodShell = lazyPage(() => import('./pages/GodShell'))
const GodOrganizations = lazyPage(() => import('./pages/GodOrganizations'))
// Executive Suite — brand-scoped read-only portal. Separate shell from the
// owner shell (GodShell) and from the tenant Layout. An executive sees their
// brand's KPIs and customer portfolio; they cannot enter workspaces or use
// any owner controls. Internal terminology (god, etc.) never appears here.
const ExecutiveSuite = lazyPage(() => import('./pages/executive/ExecutiveSuite'))
const ExecutiveCommandCenter = lazyPage(() => import('./pages/executive/ExecutiveCommandCenter'))
// PORTFOLIO REPLACES the separate Organizations and Customer Health pages —
// one set of organizations, described once, with health as a column and a
// filter rather than as a second list somewhere else.
const ExecutivePortfolio = lazyPage(() => import('./pages/executive/ExecutivePortfolio'))
const ExecutiveRevenue = lazyPage(() => import('./pages/executive/ExecutiveRevenue'))
const ExecutiveTeam = lazyPage(() => import('./pages/executive/ExecutiveTeam'))
// The organization drill-down, composed for an executive. Replaces the old
// observation shell, which framed the customer workspace dashboard in a
// read-only banner — the right screens for the person working the queue and
// the wrong ones for the executive deciding whether the business is working.
const ExecutiveOrgPerformance = lazyPage(() => import('./pages/executive/ExecutiveOrgPerformance'))
const ExecutiveWorkspace = lazyPage(() => import('./pages/executive/ExecutiveWorkspace'))
const ExecutiveWorkspaceItem = lazyPage(() => import('./pages/executive/ExecutiveWorkspaceItem'))
// Checkpoint 6 — God Mode operations. Separate files from the Command Center
// so the whole Checkpoint 6 surface can be read as one thing.
const GodSalesOps = lazyPage(() => import('./pages/GodSalesOps'))
const GodBrandDetail = lazyPage(() => import('./pages/GodBrandDetail'))
const GodProvision = lazyPage(() => import('./pages/GodProvision'))
// Platform separation + customer provisioning.
const PlatformOverview = lazyPage(() => import('./pages/god/PlatformOverview'))
const CustomerCreate = lazyPage(() => import('./pages/god/CustomerCreate'))
const CustomerDetail = lazyPage(() => import('./pages/god/CustomerDetail'))
const GodImplementations = lazyPage(() => import('./pages/GodImplementations'))
const GodImplementationDetail = lazyPage(() => import('./pages/GodImplementationDetail'))
const GodCustomers = lazyPage(() => import('./pages/GodCustomers'))
const GodOpportunities = lazyPage(() => import('./pages/god/GodOpportunities'))
const GodProposals = lazyPage(() => import('./pages/god/GodProposals'))
const GodMeetings = lazyPage(() => import('./pages/god/GodMeetings'))
const GodControlAudit = lazyPage(() => import('./pages/GodControlAudit'))
// Executive portfolio assignment — the management surface the executive
// authority needs. Without it, per-organization access would be settable only
// by a developer, which is the failure mode this platform keeps refusing.
const GodExecutiveAccess = lazyPage(() => import('./pages/god/GodExecutiveAccess'))
// PRICING & COMPENSATION. Discount floors and commission plans, editable by the
// owner. Registered BEFORE the /god/* catch-all below or it would silently
// render the Command Center instead.
const GodPricingCompensation = lazyPage(() => import('./pages/god/GodPricingCompensation'))
const GodBillingOps = lazyPage(() => import('./pages/god/GodBillingOps'))
// Customer 360 — one customer's whole commercial and lifecycle picture. Its
// route is registered as /god/customers/:orgId/360, three segments, so it
// cannot be shadowed by the two-segment CustomerDetail route above it.
const Customer360 = lazyPage(() => import('./pages/god/Customer360'))
import SalesImplementations from './pages/SalesImplementations'
import Activate from './pages/Activate'
import ForgotPassword from './pages/ForgotPassword'
import LeadScraper from './pages/LeadScraper'
// ImportBatches page retired (#470 Stage D): /import-batches redirects to /imports
import ImportBatchReview from './pages/ImportBatchReview'
// UNIVERSAL INTAKE: the guided importer and its batch ledger. The legacy
// /import-batches screens stay reachable for batches created before it.
import ImportWizard from './pages/intake/ImportWizard'
import ImportLedger from './pages/intake/ImportLedger'
// CONTACTS WORKSPACE: the org's canonical contact database (read + explicit
// one-at-a-time Promote to Lead). Same guard as /imports - the contacts API
// requires import-review permission.
import Contacts from './pages/contacts/Contacts'
const MyDay = lazyPage(() => import('./pages/sales/MyDay'))
const SellCatalogue = lazyPage(() => import('./pages/sales/SellCatalogue'))
const MyPipeline = lazyPage(() => import('./pages/sales/MyPipeline'))
const ManagerCommand = lazyPage(() => import('./pages/sales/ManagerCommand'))
// Compensation Command Center (management) and My Compensation (a rep's own).
// Two screens because they are two authorities, not one screen with a flag.
const SalesShell = lazyPage(() => import('./pages/sales/SalesShell'))
import CompensationCommand from './pages/sales/CompensationCommand'
const MyCompensation = lazyPage(() => import('./pages/sales/MyCompensation'))
const OpportunityDetail = lazyPage(() => import('./pages/sales/OpportunityDetail'))
const MyAvailability = lazyPage(() => import('./pages/sales/MyAvailability'))
const TeamAvailability = lazyPage(() => import('./pages/sales/TeamAvailability'))
const TeamCalendar = lazyPage(() => import('./pages/sales/TeamCalendar'))
const TeamProposals = lazyPage(() => import('./pages/sales/TeamProposals'))
// DEMOS TO BUILD — the queue, and the workspace a job opens into. Both are
// Sales Workspace pages: a demo is a stage on an opportunity, so the work of
// building one belongs beside the deal rather than in God Mode.
const DemoQueue = lazyPage(() => import('./pages/sales/DemoQueue'))
const DemoBuild = lazyPage(() => import('./pages/sales/DemoBuild'))
const Salespeople = lazyPage(() => import('./pages/sales/Salespeople'))
const Prospects = lazyPage(() => import('./pages/sales/Prospects'))
// Simplified Sales Workspace screens (Lane F, #281).
const FollowUps = lazyPage(() => import('./pages/sales/FollowUps'))
const LeadDetails = lazyPage(() => import('./pages/sales/LeadDetails'))
const BookDemo = lazyPage(() => import('./pages/sales/BookDemo'))
const SimplePipeline = lazyPage(() => import('./pages/sales/SimplePipeline'))
const SalesAppointments = lazyPage(() => import('./pages/sales/SalesAppointments'))
const MyResults = lazyPage(() => import('./pages/sales/MyResults'))
const GodUsers = lazyPage(() => import('./pages/god/GodUsers'))
const Workspaces = lazyPage(() => import('./pages/god/Workspaces'))
const UserAccessDiagnostic = lazyPage(() => import('./pages/god/UserAccessDiagnostic'))
const QualificationDiagnostic = lazyPage(() => import('./pages/god/QualificationDiagnostic'))
const GodTwilioDiagnostics = lazyPage(() => import('./pages/god/GodTwilioDiagnostics'))
const GodEmailDiagnostics = lazyPage(() => import('./pages/god/GodEmailDiagnostics'))
const GodJobRuns = lazyPage(() => import('./pages/god/GodJobRuns'))
const GodLeadBrowser = lazyPage(() => import('./pages/god/GodLeadBrowser'))
const LeadIntelligence = lazyPage(() => import('./pages/god/LeadIntelligence'))
const FeatureEntitlements = lazyPage(() => import('./pages/god/FeatureEntitlements'))
const GodVoiceConfig = lazyPage(() => import('./pages/god/GodVoiceConfig'))
const GodRevenueHistory = lazyPage(() => import('./pages/god/GodRevenueHistory'))
const ControlRoom = lazyPage(() => import('./pages/god/ControlRoom'))
// Oct 22 2026 God Mode redesign: the Launch Board (from GitHub) and the
// Settings & Security overview. Both are new; no existing route changed.
const GodLaunchBoardPage = lazyPage(() => import('./pages/god/LaunchBoardPage'))
const GodSettingsHub = lazyPage(() => import('./pages/god/SettingsHub'))
const ProjectCommandCenter = lazyPage(() => import('./pages/program/ProjectCommandCenter'))
const RoadmapBoard = lazyPage(() => import('./pages/god/RoadmapBoard'))
const GodLaunches = lazyPage(() => import('./pages/god/GodLaunches'))
import HelpSupport from './pages/HelpSupport'
const GodSupport = lazyPage(() => import('./pages/god/GodSupport'))
// AI OPERATIONS. The platform-level view of the AI workforce — the dark-launch
// state, the supervisor read for one customer, inbound nobody could place, and
// the synthetic proofs. Registered BEFORE the God catch-all route below.
//
// THE WILDCARD IS SPELLED OUT IN WORDS ON PURPOSE. `scripts/
// smoke_platform_frontend.py` strips block comments with a non-greedy
// /* ... */ regex BEFORE it strips line comments, so a `//` line that
// contains the two characters that open a block comment silently swallows
// every line up to the next close — which deleted `<ContextBanner />` from
// what that gate was reading and failed it. Inside a `{/* ... */}` block the
// same characters are harmless, which is why the route comment below may
// write the path out in full and this one may not.
const GodAIOperations = lazyPage(() => import('./pages/god/GodAIOperations'))
const GodAIControl = lazyPage(() => import('./pages/god/GodAIControl'))
const GodMaintenanceOps = lazyPage(() => import('./pages/god/GodMaintenanceOps'))
// GOD MODE -> MANAGE ACCESS. One person, every context they hold, corrected in
// place. Registered BEFORE the God catch-all route below, or it would silently
// render the Command Center instead.
//
// THE WILDCARD USED TO BE SPELLED OUT HERE and it was breaking GATE 29. See
// the note on the AI Operations import above: a `//` line containing the two
// characters that open a block comment makes that gate's comment stripper
// swallow everything up to the next close — in this case the entire
// ProtectedRoute body, so `scripts/smoke_platform_frontend.py` could not see
// `<ContextBanner />` and reported the banner as missing from every tenant
// screen. The banner was always there; the gate was reading a hole.
const GodAccess = lazyPage(() => import('./pages/god/GodAccess'))
const GodAccessSetup = lazyPage(() => import('./pages/god/GodAccessSetup'))
const GodPublicIntake = lazyPage(() => import('./pages/god/GodPublicIntake'))
// ADD A PERSON. The front door for seating somebody - email first, existing
// identity reused, brand seat and/or customer workspace granted in one act.
const GodAddPerson = lazyPage(() => import('./pages/god/GodAddPerson'))
const GodDemoSuite = lazyPage(() => import('./pages/god/GodDemoSuite'))
const GodTraining = lazyPage(() => import('./pages/god/GodTraining'))
// The PRESENTER's Demo Suite and the learner's Training. Both are ordinary
// authenticated routes: the entitlement is resolved on the server per brand,
// because hiding a route is not access control.
import DemoSuite from './pages/demo/DemoSuite'
import Training from './pages/training/Training'
// YOUR AI TEAM — the customer's own view of the AI employees they have hired,
// and one employee's detail. Ordinary authenticated routes: every endpoint
// behind them resolves the workspace organization server-side and re-checks
// entitlement and activation, because hiding a route is not access control.
import AITeam from './pages/AITeam'
import AIEmployeeDetail from './pages/AIEmployeeDetail'
// GOD MODE -> AI WORKFORCE. Platform capability: the job library, the tool
// registry, activation staging, the kill switch, brand offerings, evaluation
// and simulation. Registered BEFORE the God catch-all route below, or it
// would silently render the Command Center.
//
// The wildcard is written in words here for the reason set out at length
// above the GodAIOperations import: a line comment containing the two
// characters that open a block comment makes GATE 29's stripper swallow every
// line to the next close, and it fails a check about something else entirely.
const GodWorkforce = lazyPage(() => import('./pages/god/GodWorkforce'))
// AI WORKFORCE DEPLOYMENT (T8). Two screens, two authorities, one product.
//
// The customer surface is hiring and setting up: what this business could
// hire, what it has hired, what each one still needs, and a request to start
// it. The God surface is brand commercial terms, deployment state across every
// customer, and completing an activation with a reason on it.
//
// Registered BEFORE the God catch-all route below, for the same reason
// GodWorkforce is: a route added after it renders the Command Center and looks
// like a broken link rather than a routing mistake.
import AIWorkforce from './pages/AIWorkforce'
// T9 — AI Workforce Command. The management surface above T6/T7/T8: what
// needs a person, what each employee produced, what is failing and what it is
// costing. It reads their authoritative records and delegates every action
// back to the layer that owns it.
import AIWorkforceCommand from './pages/AIWorkforceCommand'
import AIWorkforceEmployee from './pages/AIWorkforceEmployee'
import AIWorkforceHome from './pages/AIWorkforceHome'
const GodAIWorkforceBuilder = lazyPage(() => import('./pages/god/GodAIWorkforceBuilder'))
import { getCurrentUser, startKeepAlive, startRefreshLoop, getOrgContext,
         api, fetchMyContexts, setWorkspaceContext, getWorkspaceContext, setBrandContext, getAcqClientView,
         clearWorkspaceContext, getBranding, fetchAndStoreBranding } from './api/client'
import { decideWorkspaceAccess, contextsListWorkspace,
         VERIFYING, AUTHORIZED, DENIED, UNVERIFIED } from './auth/workspaceGuard'
import { roleOf, routeFeatureDenied } from './auth/workspaceAuthority'
import { enterCustomer, exitCustomer } from './pages/god/enterCustomer'
import { olpWorkspaceView } from './brand/olpNav'

function isAuthenticated() {
  // Check both keys: af_token is the current key, bookaboost_token is the legacy key.
  return !!(localStorage.getItem('af_token') || localStorage.getItem('bookaboost_token'))
}

function mustChangePassword() {
  const user = getCurrentUser()
  return !!user?.must_change_password
}

function ProtectedRoute({ children, requireAdmin = false, requireSuperAdmin = false,
                         requireGodAdmin = false, feature = null, bare = false }) {
  if (!isAuthenticated()) return <Navigate to="/login" replace />
  if (mustChangePassword()) return <Navigate to="/change-password" replace />
  const user = getCurrentUser()

  // ── THE ROLE IN THIS WORKSPACE, AND WHAT THIS WORKSPACE HAS ─────────────
  //
  // `role` was `user.role` from localStorage — one value for a whole human.
  // A person who administers customer A and is an ordinary user of customer B
  // passed every `requireAdmin` route inside B by typing the URL, and the
  // server agreed with them, because `require_admin` read the same column.
  // Both ends now resolve the ACTIVE workspace's membership role.
  //
  // `feature` is new. Nothing in this file could express "this route belongs
  // to a module this customer may not have", so a zero-feature organization
  // reached /leads, /campaigns, /crm, /users, /reports, /imports and the rest
  // by typing them. The server refuses those now with 402; this stops the
  // browser walking into the refusal and showing a broken screen.
  //
  // NEITHER IS ACCESS CONTROL. Every route behind this is enforced on the
  // server. This decides what the app OFFERS, and offering a door that opens
  // onto a 402 is the defect being closed.
  const branding = getBranding()
  // THE SHARED ANSWER. The same two helpers the sidebar and the dashboard use,
  // so a route cannot decide a module is available while the nav hides it, or
  // the reverse. See auth/workspaceAuthority.js.
  const role = roleOf(branding, user)
  // THE SAME EXPRESSION THE SIDEBAR AND THE DASHBOARD EVALUATE — not a fourth
  // paraphrase of it. This read `featuresOf(branding)` and then exempted
  // `role !== 'god_admin'`, which exempted god from the route but not
  // super_admin, while the sidebar exempted BOTH from everything. A route that
  // refuses what the nav offers, or offers what the nav refuses, is the defect
  // regardless of which direction it points. See auth/workspaceRules.js.
  const featureOff = routeFeatureDenied(feature, branding, user, getOrgContext())

  // A REFUSAL IS SHOWN, NOT SWALLOWED.
  //
  // These three checks used to `<Navigate to="/" replace />`, so a user who
  // clicked a nav item they could not open simply landed back on Overview.
  // From their side that is indistinguishable from a dead button or a broken
  // app, and it is the reason "the Availability link does nothing" got
  // reported as a routing bug rather than as a permission one.
  //
  // Refusing still refuses — nothing below grants access. The user keeps the
  // Layout and the nav, so the screen is never a dead end, and the URL stays
  // put so a refresh shows the same honest answer instead of silently
  // rewriting where they asked to go.
  const denied = (
    featureOff ||
    (requireGodAdmin && role !== 'god_admin') ||
    (requireSuperAdmin && role !== 'super_admin' && role !== 'god_admin') ||
    (requireAdmin && role !== 'org_admin' && role !== 'super_admin' && role !== 'god_admin')
  )
  if (denied) {
    const required = featureOff ? ('feature:' + feature)
      : requireGodAdmin ? 'god_admin'
      : requireSuperAdmin ? 'super_admin'
      : 'org_admin'
    return (
      <Layout>
        <ContextBanner />
        <Unauthorized
          required={required}
          role={role}
          path={typeof window !== 'undefined' ? window.location.pathname : ''}
        />
      </Layout>
    )
  }
  // The context banner wraps every tenant screen, not just a chosen few. The
  // owner is most likely to forget which customer they entered on the ordinary
  // pages — the leads list, a lead detail — which is exactly where a banner
  // that only appeared on special screens would be missing.
  // `bare`: a screen that brings its own full-page shell (the SCI Family
  // Service Center has its own navigation). Same checks above; only the
  // tenant Layout chrome is left out. The context banner stays.
  if (bare) return <><ContextBanner />{children}</>
  return <ProgramOnlyGate><ExperienceGate><Layout><ContextBanner />{children}</Layout></ExperienceGate></ProgramOnlyGate>
}

/**
 * A PROGRAM WORKSPACE NEVER DRAWS THE GENERAL PLATFORM. The server says which
 * experience the current workspace is (Wholesale / SCI / Roofing); any
 * general-platform page opened there goes to that program's home instead.
 * Not authorization - the server refuses those APIs as well.
 */
function ExperienceGate({ children }) {
  const { phase, ctx } = useAuthorizedContexts()
  const user = getCurrentUser()
  const here = typeof window !== 'undefined' ? window.location.pathname : ''
  if (phase === 'loading' && !ctx) return null
  // EvoSys staff looking through a client's portal see exactly the client's
  // pages: a general-platform screen opened then goes to the portal, the same
  // as for the client's own login (the server applies the client's lock too).
  const ownWay = ['/program/acquisition', '/acquisition-ops', '/workspaces', '/god', '/login', '/logout', '/change-password']
  if (getAcqClientView() && !ownWay.some(p => here === p || here.startsWith(p + '/'))) {
    return <Navigate to="/program/acquisition" replace />
  }
  const to = experienceRedirect(ctx, here, getWorkspaceContext(), user?.organization_id, user?.role)
  if (to) return <Navigate to={to} replace />
  return children
}

/**
 * A login that belongs only to program workspaces (e.g. SCI staff) never sees
 * the general platform screens: any of them sends it back to its program.
 * The server builds `program_only`; the browser only follows it.
 */
const PROGRAM_OK_PATHS = ['/change-password', '/login', '/logout']
function ProgramOnlyGate({ children }) {
  const { phase, ctx } = useAuthorizedContexts()
  const here = typeof window !== 'undefined' ? window.location.pathname : ''
  if (phase === 'loading' && !ctx) return null
  if (ctx?.program_only && !PROGRAM_OK_PATHS.includes(here)) {
    const ws = (ctx.workspace_contexts || [])[0]
    if (ws?.organization_id) {
      if (getWorkspaceContext() !== ws.organization_id) setWorkspaceContext(ws.organization_id)
      return <Navigate to="/program" replace />
    }
  }
  return children
}

/**
 * SalesRoute — the Sales Workspace frame, deliberately NOT the tenant Layout.
 *
 * A brand-sales user has no customer organization, so wrapping them in Layout
 * would hand them a nav pointing at tenant data they must never see. The real
 * authorization is server-side in app/services/sales_access.py; SalesShell
 * calls /sales/me and shows a plain refusal if the server says no.
 */
function SalesRoute({ children }) {
  if (!isAuthenticated()) return <Navigate to="/login" replace />
  if (mustChangePassword()) return <Navigate to="/change-password" replace />
  return <>{children}</>
}

/**
 * LaunchRoute — the Launch Engine frame, also not the tenant Layout.
 *
 * LaunchPad renders its own full-page brand shell; the tenant nav alongside it
 * would be two chromes arguing on one screen.
 *
 * THIS GATE IS A REDIRECT, NOT AUTHORIZATION. It stops an anonymous visitor
 * reaching the page at all. WHICH customer's intake they get is decided
 * server-side from the session — `/launch` takes no organization id in the URL
 * for anyone to change — and a customer with no implementation gets an honest
 * "not ready yet" from the API rather than an empty form to fill in.
 */
function LaunchRoute({ children }) {
  if (!isAuthenticated()) return <Navigate to="/login" replace />
  if (mustChangePassword()) return <Navigate to="/change-password" replace />
  return <>{children}</>
}

/**
 * ExecutiveRoute — the Executive Suite frame.
 *
 * No tenant Layout. No owner shell. Auth is fully server-side:
 * /executive/context returns 403 if the caller holds no brand_executive grant,
 * and ExecutiveSuite renders an access-denied screen. The route guard here only
 * enforces that the user is authenticated and has changed their password.
 */
function ExecutiveRoute({ children }) {
  if (!isAuthenticated()) return <Navigate to="/login" replace />
  if (mustChangePassword()) return <Navigate to="/change-password" replace />
  return <>{children}</>
}

/**
 * Where "/" goes.
 *
 * A user with no organization_id is a brand-sales user: the tenant Overview is
 * not merely the wrong home for them, it is a screen belonging to the other
 * domain. Send them to their own workspace instead. god_admin keeps the tenant
 * home because Mike legitimately operates across both.
 */
function DomainHome() {
  const location = useLocation()
  if (isCoverageHost()) return <ConsumerSite />
  if (isVoltHost()) return <Navigate to={{ pathname: '/volt', search: location.search, hash: location.hash }} replace />
  return <HomeRedirect />
}

function HomeRedirect() {
  if (!isAuthenticated()) return <Navigate to="/login" replace />
  if (mustChangePassword()) return <Navigate to="/change-password" replace />
  const user = getCurrentUser()
  // `!organization_id` was the whole test, and it was a guess dressed as a
  // rule: a NULL column meant brand sales because tenancy WAS that column.
  // A person can now hold customer_org memberships with no column value at
  // all, so this asks the server which contexts they actually have. While the
  // answer is in flight the old assumption stands, so nothing regresses for
  // the users it was already right about.
  //
  // `ctx` is null until the server answers and null again if it never does, so
  // a failure falls through to the pre-existing legacy behaviour below rather
  // than to a refusal. This is a REDIRECT, not a guard: nothing it does grants
  // anything, and the workspace it sends you to checks you on arrival.
  const { ctx } = useAuthorizedContexts()
  if (ctx) {
    const def = ctx.default_context || {}
    // Executive Suite — brand_executive grant. Highest routing priority because
    // this is the primary context the person was invited into. The back-office
    // switch lives inside the Executive Suite shell for users who also hold
    // a sales grant.
    if (def.type === 'executive') {
      return <Navigate to="/executive" replace />
    }
    // SCI-only manager: straight into the SCI front door. Anyone else with a
    // single workspace keeps the route they always had.
    if (shouldLandInSci(ctx)) {
      return <Navigate to="/sci" replace />
    }
    // INSIDE A WORKSPACE, "Overview" (/) STAYS IN IT. The sidebar's Overview
    // is `/`; it used to fall through to the login default below, so Atlantis'
    // Overview sent wholesale@ back to Wholesale. Login and the program
    // launcher always set the selection first, so a fresh login still lands
    // on its default; this only keeps a person where they already chose to be.
    const chosen = user?.role !== 'god_admin' && user?.role !== 'super_admin'
      ? (ctx.workspace_contexts || []).find(w => w.organization_id === getWorkspaceContext())
      : null
    if (chosen && def.type !== 'executive') {
      return <Navigate to={'/workspace/' + chosen.organization_id} replace />
    }
    // A named product seat on the person's own home organization is their
    // home program (server-decided): open it, never a previously selected app.
    if (def.type === 'product' && def.path) {
      return <Navigate to={def.path} replace />
    }
    // A multi-program administrator starts at the program portal, never the
    // host organization's generic dashboard or the previously selected app.
    if (def.type === 'workspace_selector') {
      return <Navigate to="/workspaces" replace />
    }
    const selected = user?.role !== 'god_admin'
      ? (ctx.workspace_contexts || []).find(w => w.organization_id === getWorkspaceContext())
      : null
    const selectedProgram = workspaceProgramDestination(selected)
    if (selectedProgram) return <Navigate to={selectedProgram} replace />
    if (def.type === 'workspace' && def.organization_id) {
      return <Navigate to={'/workspace/' + def.organization_id} replace />
    }
    if (def.type === 'workspace_selector') {
      return <Navigate to="/workspaces" replace />
    }
    if (ctx.has_back_office && ctx.workspace_count === 0 &&
        user?.role !== 'god_admin') {
      return <Navigate to="/sales" replace />
    }
    return <ProtectedRoute><AgencyHomeGate><Overview /></AgencyHomeGate></ProtectedRoute>
  }
  if (user && user.role !== 'god_admin' && !user.organization_id) {
    return <Navigate to="/sales" replace />
  }
  return <ProtectedRoute><AgencyHomeGate><Overview /></AgencyHomeGate></ProtectedRoute>
}

/**
 * The authorized-context list, fetched once and shared.
 *
 * The browser NEVER derives a context. Every consumer of this reads the
 * server's answer, and a failure yields null so callers fall back to their
 * pre-existing behaviour rather than inventing access.
 */
function useAuthorizedContexts() {
  const [state, setState] = useState({ phase: 'loading', ctx: null, error: null })
  // Bumped by retry(). A guard that can only fail once is a dead end for the
  // person reading it; this is what makes "Try again" mean anything.
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let live = true
    setState(s => ({ phase: 'loading', ctx: s.ctx, error: null }))
    // force on a retry only: the first call shares the fetch the login
    // redirect already made, and a retry must not be served the memo.
    fetchMyContexts({ force: attempt > 0 })
      .then(d => { if (live) setState({ phase: 'ready', ctx: d, error: null }) })
      // THE ERROR IS KEPT, NOT DISCARDED. It used to become `null`, which is
      // the same value as "not loaded yet" and the same value as "loaded, and
      // you have nothing" - three different facts collapsed into one, and the
      // caller had to guess which it was holding.
      .catch(err => { if (live) setState({ phase: 'error', ctx: null, error: err }) })
    return () => { live = false }
  }, [attempt])

  return {
    phase: state.phase,
    ctx: state.ctx,
    error: state.error,
    retry: () => setAttempt(a => a + 1),
  }
}

/**
 * NO WRONG-BRAND FLASH. A workspace's home (Overview, the energy / agency
 * dashboards, the sidebar) is chosen from the STORED branding. Right after a
 * switch that cache still describes the previous workspace, so the generic
 * EvoSys dashboard painted first and the real one replaced it a moment later
 * (Atlantis, 2026-10-20). Nothing renders until the stored branding is the
 * selected workspace's own.
 */
function WorkspaceBrandReady({ organizationId, children }) {
  const cached = getBranding()
  const fits = !organizationId || cached?.organization_id === organizationId
  const [state, setState] = useState(fits ? 'ready' : 'loading')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (fits) { setState('ready'); return undefined }
    let alive = true
    setState('loading')
    fetchAndStoreBranding().then(b => {
      if (alive) setState(b?.organization_id === organizationId ? 'ready' : 'error')
    }).catch(() => { if (alive) setState('error') })
    return () => { alive = false }
  }, [organizationId, fits, attempt])
  if (state === 'ready' && fits) return children
  return <main style={{ minHeight: '80vh', display: 'grid', placeItems: 'center', padding: 24 }}>
    <div style={{ maxWidth: 420, textAlign: 'center', color: 'var(--text-secondary)' }}>
      {state === 'error' ? <>
        <h1 style={{ fontSize: 22 }}>Could not open this program</h1>
        <p>Your workspace could not be verified. Nothing was changed.</p>
        <button type="button" onClick={() => setAttempt(a => a + 1)}>Try again</button>
        <a href="/workspaces" style={{ display: 'block', marginTop: 14 }}>Switch program</a>
      </> : <span role="status">Opening your program…</span>}
    </div>
  </main>
}

/**
 * Validate the newly selected product workspace branding BEFORE navigating
 * to a feature-guarded app. Cached SCI or Roofing branding must not cause a
 * false refusal when switching to Wholesale.
 */
function ProductWorkspaceLaunch({ organizationId, destination }) {
  const [state, setState] = useState('loading')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let alive = true
    setState('loading')
    fetchAndStoreBranding().then(b => {
      if (alive) setState(b?.organization_id === organizationId ? 'ready' : 'error')
    }).catch(() => { if (alive) setState('error') })
    return () => { alive = false }
  }, [organizationId, attempt])
  if (state === 'ready') return <Navigate to={destination} replace />
  return <main style={{ minHeight: '80vh', display: 'grid', placeItems: 'center', padding: 24 }}>
    <div style={{ maxWidth: 420, textAlign: 'center' }}>
      <h1 style={{ fontSize: 23 }}>{state === 'loading' ? 'Opening your program…' : 'Could not open this program'}</h1>
      {state === 'error' && <>
        <p>Your workspace could not be verified. Nothing was changed.</p>
        <button type="button" onClick={() => setAttempt(a => a + 1)}>Try again</button>
        <a href="/workspaces" style={{ display: 'block', marginTop: 14 }}>Choose another program</a>
      </>}
    </div>
  </main>
}

/**
 * WorkspaceRoute — entering one customer workspace.
 *
 * The id in the URL is checked SERVER-SIDE before anything renders. A person
 * who types another customer's id gets the same refusal as a person who never
 * saw a button, which is the only arrangement where hiding the button is
 * cosmetic rather than load-bearing.
 *
 * ── WHY THIS WAS REWRITTEN ────────────────────────────────────────────────
 * The first version asked one question - GET /auth/workspace/{id} - and ran
 * `.catch(() => denied)` over the answer. So it had two states where the
 * problem has four, and every way of not getting an answer arrived at the
 * screen that says "You don't have access to this page":
 *
 *     401 while the session was settling  -> "no access"
 *     500 from the server                 -> "no access"
 *     a dropped connection / cold start   -> "no access"
 *     404 from an older backend           -> "no access"
 *     403, an actual refusal              -> "no access"   (the only true one)
 *
 * The fix is NOT to fail open. It is to stop pretending the browser knows
 * something it was never told, and it has two halves:
 *
 * 1. THE EXTRA HOP IS GONE FOR THE PEOPLE IT WAS HURTING. /auth/my-contexts
 *    is the canonical, server-built list of every context this caller may
 *    enter - the same list the login redirect navigates from and the switcher
 *    renders. If the server put this workspace in it, that IS the server's
 *    answer, already given. Asking a second endpoint the same question a few
 *    hundred milliseconds later added no authority; it added one more request
 *    that could fail, and one more failure that got read as a refusal.
 *
 * 2. FOUR STATES, and only one of them accuses anybody. VERIFYING renders
 *    neither the workspace nor a refusal. AUTHORIZED renders the workspace.
 *    DENIED requires an authenticated HTTP 403 from the enforcement endpoint.
 *    UNVERIFIED - anything else - says the check could not be completed and
 *    offers to retry. It does not enter the workspace either: not failing
 *    open and not failing shut are the same requirement seen from two sides.
 *
 * Nothing here grants access. The backend re-checks customer_org membership
 * on every request inside the workspace, exactly as before.
 */
function WorkspaceRoute() {
  const { organizationId } = useParams()
  const { phase: contextsPhase, ctx, error: contextsError,
          retry: retryContexts } = useAuthorizedContexts()
  const [confirm, setConfirm] = useState({ phase: 'idle', error: null })
  const [confirmAttempt, setConfirmAttempt] = useState(0)

  // Only when the server's own list does NOT name this workspace. For every
  // advisor with one workspace - Jason's shape - this is false and no second
  // request is ever made.
  const listed = contextsListWorkspace(ctx, organizationId)
  const needsConfirmation = contextsPhase === 'ready' && !listed

  useEffect(() => {
    if (!needsConfirmation) {
      setConfirm({ phase: 'idle', error: null })
      return
    }
    let live = true
    setConfirm({ phase: 'loading', error: null })
    api.get('/auth/workspace/' + organizationId)
      .then(() => { if (live) setConfirm({ phase: 'ok', error: null }) })
      // The error OBJECT is kept, not its message. `err.status` is the whole
      // point: it is the difference between a refusal and a bad afternoon.
      .catch(err => { if (live) setConfirm({ phase: 'error', error: err }) })
    return () => { live = false }
  }, [needsConfirmation, organizationId, confirmAttempt])

  const decision = decideWorkspaceAccess({
    organizationId,
    contextsPhase,
    contexts: ctx,
    contextsError,
    confirmPhase: confirm.phase,
    confirmError: confirm.error,
  })

  if (!isAuthenticated()) return <Navigate to="/login" replace />
  if (mustChangePassword()) return <Navigate to="/change-password" replace />

  const here = typeof window !== 'undefined' ? window.location.pathname : ''

  if (decision.state === AUTHORIZED) {
    // WRITTEN DURING RENDER, DELIBERATELY. Effects run child-first, so setting
    // this in an effect here would land AFTER Overview's first burst of
    // requests, and that burst would carry the previous workspace's header -
    // a wrong-numbers bug, which is worse than an error because it looks fine.
    // Idempotent and guarded, so it is a write at most once per entry.
    // VOLT MARKETING (#535) IS ITS OWN PROGRAM: its organization is never the
    // general workspace. Staff the server confirmed for it open VOLT Operations.
    const voltEntry = (ctx?.volt_contexts || []).find(v => v && v.organization_id === organizationId)
    if (voltEntry) { clearWorkspaceContext(); return <Navigate to={voltEntry.path} replace /> }
    if (getWorkspaceContext() !== organizationId) setWorkspaceContext(organizationId)
    // A PROGRAM WORKSPACE (SCI) IS ITS OWN SUITE. Entering it opens the program
    // center - never the general workspace tools - for every login, the
    // executive switching in included.
    const entry = (ctx?.workspace_contexts || []).find(w => w && w.organization_id === organizationId)
    const programDestination = workspaceProgramDestination(entry)
    if (programDestination) return <Navigate to={programDestination} replace />
    // Other dedicated programs (Insurance -> /agency) open their own home
    // directly, after this workspace's branding is verified.
    const entryHome = programEntry(entry)
    if (entryHome && !new URLSearchParams(typeof window !== 'undefined' ? window.location.search : '').get('product')) {
      return <ProductWorkspaceLaunch organizationId={organizationId} destination={entryHome} />
    }
    // A Wholesale workspace (server-decided experience) opens Wholesale through
    // the verified product hand-off - never the general platform Overview.
    if (entry?.experience === 'wholesale' && !new URLSearchParams(
      typeof window !== 'undefined' ? window.location.search : '').get('product')) {
      const path = productWorkspaceDestination(ctx, organizationId, 'wholesale')
      if (path) return <ProductWorkspaceLaunch organizationId={organizationId} destination={path} />
    }
    // Product entries are likewise proven by the server context list and
    // the product's own endpoint guard, never by a query parameter alone.
    const requestedProduct = new URLSearchParams(
      typeof window !== 'undefined' ? window.location.search : ''
    ).get('product')
    if (requestedProduct) {
      const path = productWorkspaceDestination(ctx, organizationId, requestedProduct)
      // An OLP workspace card (Land Partners, Farm & Ranch) opens a screen inside
      // the SAME server-proven Wholesale product. Only these fixed screens are
      // accepted, so the parameter can never send anyone anywhere else.
      const view = requestedProduct === 'wholesale' && path ? olpWorkspaceView(
        new URLSearchParams(typeof window !== 'undefined' ? window.location.search : '').get('view')) : null
      if (path) return <ProductWorkspaceLaunch organizationId={organizationId} destination={view || path} />
      return <Navigate to="/workspaces" replace />
    }
    // ProtectedRoute already wraps its children in Layout + ContextBanner; the
    // second banner this used to add was the same banner drawn twice.
    return <WorkspaceBrandReady organizationId={organizationId}>
      <ProtectedRoute><AgencyHomeGate><Overview /></AgencyHomeGate></ProtectedRoute>
    </WorkspaceBrandReady>
  }

  if (decision.state === DENIED) {
    // A refused workspace must not leave its id selected - every later request
    // would keep asking for a door the server has closed.
    if (getWorkspaceContext() === organizationId) clearWorkspaceContext()
    return (
      <Layout>
        <Unauthorized
          required="workspace membership"
          role={getCurrentUser()?.role}
          path={here}
        />
      </Layout>
    )
  }

  if (decision.state === UNVERIFIED) {
    // NOT entered, NOT refused. The selection is left alone: it is not known
    // to be wrong, and clearing it would silently change what the next request
    // asks for on the strength of a failure.
    return (
      <Layout>
        <VerificationUnavailable
          status={decision.status}
          message={decision.message}
          path={here}
          onRetry={() => { retryContexts(); setConfirmAttempt(a => a + 1) }}
        />
      </Layout>
    )
  }

  // VERIFYING - and this is the state that must render nothing rather than
  // guess. It also covers the 401 case, where the API client is already on its
  // way to /login.
  return null
}

/**
 * SciFrontDoor - /sci. Auth required; selects the SCI workspace only for a
 * caller whose server-built context list contains it, then opens Program Center.
 * A platform owner without an SCI membership is sent to the Platform Console
 * (God Mode enters a customer explicitly). Everyone else is refused cleanly.
 */
// /sci?to=live lands on the phone screen instead of the full Program Center.
function sciLanding() {
  try {
    const to = new URLSearchParams(window.location.search).get('to')
    // One SCI shell (Oct 16): every entry opens SCI Live; ?to=center opens the
    // Program Overview inside the same shell.
    return to === 'center' ? '/program?tab=dashboard' : '/program/live'
  }
  catch { return '/program/live' }
}

/** /program with no screen named opens SCI Live, the first item of the one
    SCI menu. Any deep link (?tab=, ?person=, ?location=, ?q=) still opens
    that exact program screen inside the same shell. */
function ProgramEntry() {
  const { search } = useLocation()
  if (!new URLSearchParams(search).toString()) return <Navigate to="/program/live" replace />
  return <ProgramCenter />
}

/** /program/incident/:id - the link in a system-check alert text and email.
    Signed out: to sign-in, and back HERE afterwards (?next=). Signed in: the
    server finds the incident and refuses it unless this login manages ITS
    workspace; that workspace is then selected and the incident opens inside
    the program shell. The URL carries only the random incident id. */
function IncidentEntry() {
  const { incidentId } = useParams()
  const { pathname } = useLocation()
  if (!isAuthenticated()) return <Navigate to={'/login?next=' + encodeURIComponent(pathname)} replace />
  return <ProtectedRoute bare><IncidentOpen incidentId={incidentId} /></ProtectedRoute>
}

function IncidentOpen({ incidentId }) {
  const navigate = useNavigate()
  const [err, setErr] = useState('')
  useEffect(() => {
    let alive = true
    api.get('/program/incidents/' + encodeURIComponent(incidentId))
      .then(d => {
        if (!alive) return
        if (d && d.organization_id) setWorkspaceContext(d.organization_id)
        navigate('/program?incident=' + encodeURIComponent(incidentId), { replace: true })
      })
      .catch(e => { if (alive) setErr((e && (e.detail || e.message)) || 'This incident could not be opened.') })
    return () => { alive = false }
  }, [incidentId, navigate])
  if (err) {
    return (
      <div style={{ padding: 32, maxWidth: 560 }} role="alert">
        <h2>This incident could not be opened</h2>
        <p>{err}</p>
        <p>Incidents open only for a manager of the workspace they belong to.</p>
        <a href="/workspaces">Choose your business</a>
      </div>
    )
  }
  return <div style={{ padding: 32 }}>Opening the incident…</div>
}

/** /program/import - SCI's Import Leads (the Intelligent Lead Importer, SCI
    target). Inside the SCI area: a program-only login is never sent to the
    general platform from here. Its requests carry the SCI workspace like every
    SCI screen; a program-only login with none selected yet gets its program
    workspace selected first (the same rule as ProgramOnlyGate) - in an
    effect, and the importer is not drawn until it is done, because the
    importer's first requests must already carry that workspace. */
function SciImportEntry() {
  const { phase, ctx } = useAuthorizedContexts()
  const needsWorkspace = !!(ctx?.program_only && !getWorkspaceContext()
                            && (ctx.workspace_contexts || [])[0]?.organization_id)
  const [ready, setReady] = useState(false)
  useEffect(() => {
    if (phase === 'loading' && !ctx) return
    if (needsWorkspace) setWorkspaceContext(ctx.workspace_contexts[0].organization_id)
    setReady(true)
  }, [phase, ctx, needsWorkspace])
  if (!ready) return null
  return <SciImport />
}

function SciFrontDoor() {
  const { phase, ctx, retry } = useAuthorizedContexts()
  const navigate = useNavigate()
  const [godEntry, setGodEntry] = useState({ phase: 'idle', error: null })
  const [godEntryAttempt, setGodEntryAttempt] = useState(0)

  const user = getCurrentUser()
  const decision = phase === 'ready' && ctx ? decideSciDoor(ctx) : null

  useEffect(() => {
    if (!isAuthenticated() || mustChangePassword()) return
    if (!decision || decision.state !== 'god' || user?.role !== 'god_admin') return
    if (godEntry.phase !== 'idle') return

    let live = true
    setGodEntry({ phase: 'loading', error: null })

    ;(async () => {
      try {
        // God Mode has no SCI workspace membership by design. Resolve the one
        // canonical SCI customer and enter it through the SAME audited
        // customer-context path used everywhere else in God Mode. This grants
        // no membership; enterCustomer() refuses to continue if the server
        // reports that membership counts changed.
        const q = encodeURIComponent('Service Corporation International')
        const data = await api.get(
          '/god/orgs?search=' + q + '&status=active&limit=20',
          { skipRedirect: true, noOrgContext: true }
        )
        const orgs = Array.isArray(data?.orgs) ? data.orgs : []
        const exact = orgs.filter(o =>
          o &&
          o.is_active !== false &&
          String(o.name || '').trim().toLowerCase() === SCI_ORG_NAME
        )

        if (exact.length !== 1) {
          throw new Error(
            exact.length === 0
              ? 'SCI workspace could not be found.'
              : 'More than one SCI workspace matched. Entry was stopped.'
          )
        }

        // God enters by audited organization override, not workspace membership.
        // Clear any stale X-Workspace-Id first; otherwise Program endpoints can
        // interpret the old workspace id as a membership-scoped request and
        // correctly refuse a god_admin who does not hold that membership.
        clearWorkspaceContext()
        await enterCustomer(exact[0].id, exact[0].name)
        if (live) navigate(sciLanding(), { replace: true })
      } catch (err) {
        if (live) {
          setGodEntry({
            phase: 'error',
            error: err?.message || 'Could not enter the SCI workspace.',
          })
        }
      }
    })()

    return () => { live = false }
  }, [decision?.state, godEntryAttempt, navigate, user?.role])

  if (!isAuthenticated()) return <Navigate to="/login" replace />
  if (mustChangePassword()) return <Navigate to="/change-password" replace />
  const here = typeof window !== 'undefined' ? window.location.pathname : ''

  if (phase === 'error') {
    return (
      <Layout>
        <VerificationUnavailable status={null} message="Could not confirm your access."
                                 path={here} onRetry={retry} />
      </Layout>
    )
  }

  if (phase !== 'ready' || !ctx || !decision) {
    return (
      <div role="status" aria-live="polite"
           style={{ minHeight: '60vh', display: 'grid', placeItems: 'center',
                    padding: 24, color: 'var(--text-secondary)' }}>
        Confirming SCI access…
      </div>
    )
  }

  if (decision.state === 'enter') {
    if (getWorkspaceContext() !== decision.organizationId) {
      setWorkspaceContext(decision.organizationId)
    }
    return <Navigate to={sciLanding()} replace />
  }

  if (decision.state === 'god') {
    if (godEntry.phase === 'error') {
      return (
        <div style={{ maxWidth: 560, margin: '12vh auto', padding: '0 24px' }}>
          <h1 style={{ fontSize: 22, marginBottom: 8 }}>SCI access could not be opened</h1>
          <p style={{ color: 'var(--text-secondary)', lineHeight: 1.6 }}>
            {godEntry.error || 'The SCI workspace could not be entered.'}
          </p>
          <div style={{ display: 'flex', gap: 10, marginTop: 20, flexWrap: 'wrap' }}>
            <button
              type="button"
              onClick={() => {
                setGodEntry({ phase: 'idle', error: null })
                setGodEntryAttempt((n) => n + 1)
              }}
              style={{ padding: '10px 16px', borderRadius: 8, cursor: 'pointer' }}
            >
              Try again
            </button>
            <button
              type="button"
              onClick={() => navigate('/god')}
              style={{ padding: '10px 16px', borderRadius: 8, cursor: 'pointer' }}
            >
              Back to God Mode
            </button>
          </div>
        </div>
      )
    }

    return (
      <div role="status" aria-live="polite"
           style={{ minHeight: '60vh', display: 'grid', placeItems: 'center',
                    padding: 24, color: 'var(--text-secondary)' }}>
        Entering SCI…
      </div>
    )
  }

  return (
    <Layout>
      <Unauthorized required="SCI workspace membership"
                    role={getCurrentUser()?.role} path={here} />
    </Layout>
  )
}

/**
 * WorkspaceSelector — for somebody who holds several workspaces and no back
 * office, so there is no header to hang a switcher on yet.
 */
function WorkspaceSelector() {
  const { ctx, phase, retry } = useAuthorizedContexts()
  const navigate = useNavigate()
  if (!isAuthenticated()) return <Navigate to="/login" replace />
  // Opened from the EvoSys Pro mobile app? Every workspace's Program Access /
  // Back link lands here; send this tab back to the app's Programs tab instead.
  // A web entry or a direct workspace link never sets an origin.
  const fromApp = launcherOrigin()
  if (fromApp) return <Navigate to={fromApp} replace />
  if (!ctx) {
    // On a BookaBoost address the wait and a failed load are shown in the
    // BookaBoost look; everywhere else this stays blank, exactly as before.
    if (hostTheme() === 'bookaboost') {
      return <BookaBoostProgramAccessState state={phase === 'error' ? 'error' : 'loading'} onRetry={retry} />
    }
    return null
  }
  // Restland staff (a BookIT-only login, server-decided): Restland's own
  // Program Access page - no EvoSys branding; "Open BookIT" goes to My Day.
  if (ctx.restland_staff) return <RestlandAccess ctx={ctx} />
  const workspaces = ctx.workspace_contexts || []
  const products = ctx.product_contexts || []
  const previews = ctx.preview_contexts || []
  // VOLT MARKETING (#535): a recruiting-staff login whose only destination is
  // VOLT lands in VOLT Operations, never the general workspace of its org.
  const volts = ctx.volt_contexts || []
  const voltOrgIds = new Set(volts.map(v => v.organization_id))
  const nonVolt = workspaces.filter(w => !voltOrgIds.has(w.organization_id))
  // The Deal Builders are launcher destinations too: a person with one
  // workspace AND a Deal Builder must still see Program Access, not be sent
  // straight into the workspace.
  const dealBuilders = (ctx.deal_builder?.sales ? 1 : 0) + (ctx.deal_builder?.executive ? 1 : 0)
    + (ctx.sales_team?.my_team ? 1 : 0) + (ctx.sales_team?.onboarding ? 1 : 0)
  const ownerTools = ctx.project_checklist ? 1 : 0
  const otherDestinations = products.length + previews.length + (ctx.acquisition_ops || []).length
    + (ctx.consumer_leads_contexts || []).length
    + (ctx.client_growth_contexts || []).length
    + (ctx.bookit_contexts || []).length
    + (ctx.has_back_office ? 1 : 0) + (ctx.executive_contexts || []).length + dealBuilders + ownerTools
  if (volts.length === 1 && nonVolt.length === 0 && otherDestinations === 0) {
    clearWorkspaceContext()
    return <Navigate to={volts[0].path} replace />
  }
  if (volts.length === 0 && workspaces.length === 1 && products.length === 0 && previews.length === 0
      && dealBuilders === 0 && ownerTools === 0) {
    return <Navigate to={'/workspace/' + workspaces[0].organization_id} replace />
  }
  // What a tapped card does is shared with the mobile app (/app/programs).
  return <ProgramAccessPortal contexts={ctx} onChoose={(item) => openProgramItem(item, navigate)} />
}

/**
 * THE CUSTOMER APPLICATION, ENTERED BY THE PLATFORM OWNER.
 *
 * God authority is preserved — this is not a downgrade to a tenant account and
 * no membership is created (enterCustomer asserts that against the server's own
 * memberships_before/after on every entry). What changes is only which
 * organization's data the API returns, through X-Org-Override.
 *
 * THREE THINGS THIS GUARDS, EACH OF WHICH WAS A REAL WAY TO GET HURT:
 *
 *   NO CONTEXT AT ALL. A bookmark, a refresh after exiting, or a back button
 *   landing here with no organization selected would otherwise render the
 *   tenant app scoped to nothing — empty lists that look like a broken customer
 *   rather than a missing selection. Sent to the roster to choose instead.
 *
 *   NOT GOD. The path sits under /god and the override header is a platform
 *   capability; a tenant user who types this URL gets the same not-found
 *   GodRoute gives, which does not confirm that a platform area exists.
 *
 *   STALE CONTEXT AFTER EXIT. Exiting clears the override, and browser
 *   back onto this path re-reads it at render rather than trusting a captured
 *   value — so back never resurrects a customer the owner has left.
 */
function GodCustomerAppRoute() {
  if (!isAuthenticated()) return <Navigate to="/login" replace />
  if (mustChangePassword()) return <Navigate to="/change-password" replace />

  const user = getCurrentUser()
  if (user?.role !== 'god_admin') {
    return (
      <Layout>
        <NotFound path={typeof window !== 'undefined' ? window.location.pathname : ''} />
      </Layout>
    )
  }

  // Read at RENDER, never from state captured on a previous visit. This is what
  // makes browser back/forward safe: after an exit the context is gone, and
  // returning here reads that rather than a stale copy.
  const ctx = getOrgContext()
  if (!ctx || !ctx.orgId) return <Navigate to="/god/customers" replace />

  // ProtectedRoute supplies Layout + ContextBanner, which is where VIEWING AS
  // and EXIT ORGANIZATION VIEW live. Overview is the tenant's own home screen —
  // the customer application, not a God rendering of it.
  return <ProtectedRoute><Overview /></ProtectedRoute>
}

function GodRoute({ children }) {
  if (!isAuthenticated()) return <Navigate to="/login" replace />
  if (mustChangePassword()) return <Navigate to="/change-password" replace />
  const user = getCurrentUser()
  // NOT-FOUND, deliberately, rather than the "you need god_admin" refusal used
  // for ordinary admin screens. Those screens are advertised in the customer's
  // own nav, so naming the level required is helpful. The platform area is
  // advertised to nobody: a tenant user only reaches this by typing a URL, and
  // answering "that is a platform admin page" would confirm the guess. This
  // still fixes the real bug — the click is no longer silently swallowed —
  // without telling an outsider what they found.
  if (user?.role !== 'god_admin') {
    return (
      <Layout>
        <NotFound path={typeof window !== 'undefined' ? window.location.pathname : ''} />
      </Layout>
    )
  }
  return <>{children}</>
}

/**
 * GodModeLayout — the God Mode frame.
 *
 * THE BANNER NOW REFLECTS THE REAL CONTEXT, NOT A LOCAL FLAG. It used to hold
 * an `orgSession` in React state, set by a POST /god/orgs/{id}/impersonate call
 * that established no context on the server or on the client — so the banner
 * appeared for a tenancy the API was not actually applying, and it vanished the
 * moment the page reloaded even though nothing had been exited.
 *
 * It now reads the same org context that puts `X-Org-Override` on every
 * request. Its purpose is the case where the owner walks back into God Mode
 * while still inside a customer: the whole control plane says so, and offers
 * one click to leave.
 */
function GodModeLayout({ children }) {
  const [ctx, setCtx] = useState(() => getOrgContext())

  // Re-read on focus: the context can be cleared from the tenant app's own
  // banner in another tab, and a God rail still claiming a customer would be
  // saying something untrue about what the server will do next.
  useEffect(() => {
    const sync = () => setCtx(getOrgContext())
    window.addEventListener('focus', sync)
    return () => window.removeEventListener('focus', sync)
  }, [])

  async function handleExitOrgSession() {
    await exitCustomer()
    setCtx(null)
  }

  return (
    <GodShell
      orgSession={ctx ? { org_id: ctx.orgId, org_name: ctx.orgName } : null}
      onExitOrgSession={handleExitOrgSession}
    >
      {children}
    </GodShell>
  )
}

export default function App() {
  useEffect(() => {
    if (isAuthenticated()) {
      startKeepAlive()      // ping every 14 min to prevent Render cold starts
      startRefreshLoop()    // refresh JWT every 30 min so session never expires
    }
  }, [])

  return (
    <ToastProvider>
    <BrowserRouter>
      {/* DEMO MODE BANNER — above every shell, inside the router because it
          links to the console. Renders nothing at all unless the BACKEND says
          this process is the demo environment, so a production bundle has no
          demo affordance in its DOM to find. */}
      <DemoBanner />
      {/* STAGING / QA strip: backend-reported, renders nothing outside staging. */}
      <StagingBanner />
      {/* The owner console, Sales, Executive and Wholesale areas load on first
          visit (utils/lazyPage); this is what shows for that moment. */}
      {/* Outside any shell (owner console, executive, sales) a chunk that
          cannot load after lazyPage's one reload lands on PageBoundary's
          recoverable error, not a white screen. */}
      <PageBoundary>
      <Suspense fallback={<div role="status" aria-live="polite" style={{ padding: 24, color: 'var(--text-secondary)' }}>Loading…</div>}>
      <Routes>
        {/* Independent show-and-tell page: no workspace auth, dashboards or sales navigation. */}
        <Route path="/team-prices" element={<TeamPrices />} />
        {/* Deal builders: the salesperson page holds customer prices only; the
            executive page is fetched from the backend after a server-side access
            check. The old public URL stays the executive entry point. */}
        <Route path="/team-prices/sales-deal-builder" element={<SalesDealBuilder />} />
        {/* EvoSys Pro sales team: onboarding for new people (before approval
            they can reach nothing else in the sales program) and My Team in
            the Back Office. Both are authorized on the server. */}
        <Route path="/sales-onboarding" element={<SalesRoute><SalesOnboarding /></SalesRoute>} />
        <Route path="/sales/my-team" element={<SalesRoute><SalesShell title="My Team"><MyTeam /></SalesShell></SalesRoute>} />
        <Route path="/team-prices/executive-deal-builder" element={<ExecutiveDealBuilder />} />
        <Route path="/team-prices/deal-builder.html" element={<Navigate to="/team-prices/executive-deal-builder" replace />} />
        <Route path="/login" element={isAuthenticated() ? <Navigate to="/" replace /> : <Login />} />
        <Route path="/restland" element={isAuthenticated() ? <Navigate to="/workspaces" replace /> : <Login />} />
        {/* MOBILE / PWA SHELL. Own auth gate (/m/login), own chrome; every call is an existing, server-enforced endpoint. */}
        <Route path="/m/*" element={<MobileApp />} />
        <Route path="/app/*" element={<TeamApp />} />
        {/* ── CUSTOMER WORKSPACE ENTRY ──
            Membership answers "may this person enter"; P0's lead_scope still
            answers "what may they see once inside". Two questions, two
            mechanisms, deliberately not merged. */}
        <Route path="/workspace/:organizationId" element={<WorkspaceRoute />} />
        <Route path="/workspaces" element={mustChangePassword() ? <Navigate to="/change-password" replace /> : <WorkspaceSelector />} />
        <Route path="/project-command-center" element={<ProtectedRoute bare><ProjectCommandCenter /></ProtectedRoute>} />
        {/* A God-granted preview of one deal's demo - signed in; the server re-checks the grant every open. */}
        <Route path="/previews/:grantId" element={isAuthenticated() ? <GrantedPreview /> : <Navigate to="/login" replace />} />
        <Route path="/sci" element={<SciFrontDoor />} />
        <Route path="/onboarding" element={<Onboarding />} />
        {/* Public by necessity: the invited customer has no account yet. */}
        <Route path="/activate" element={<Activate />} />
        <Route path="/forgot-password" element={<ForgotPassword />} />
        {/* Sign in with Google (#430): collects the session from a one-time ticket. */}
        <Route path="/auth/google/complete" element={<GoogleSignInComplete />} />
        <Route path="/setup-integrations" element={<SetupIntegrations />} />
        {/* ── PUBLIC customer surfaces ── no ProtectedRoute, by design ──
            A customer has no account. The token in the URL is the whole
            authorization, and the pages below never call an authenticated
            endpoint.

            NOTE: /portal/access/:token and /portal/view/:id were BUILT but
            never routed — App.jsx had no entry for either, so every magic link
            ever emailed hit the catch-all and silently redirected to "/". The
            backend was always correct; the door was missing. */}
        <Route path="/deal-room/:token" element={<DealRoom />} />
        {/* EvoSys e-signature: the signer's page. The private link is the
            whole authorization; see app/routers/esign_public_router.py. */}
        <Route path="/sign/:token" element={<SignDocument />} />
        {/* An owner gives (or declines) permission for follow-up. The private
            link is the whole authorization; see permission_public_router.py. */}
        <Route path="/permission/:token" element={<PermissionPage />} />
        <Route path="/demo/:token" element={<DemoSite />} />
        <Route path="/portal/access/:token" element={<PortalAccess />} />
        <Route path="/portal/view/:proposalId" element={<PortalViewer />} />
        {/* ── LAUNCH ENGINE ── the customer's Launch Pad.
            Two entries, one component: /launch opens on the first intake step
            and /launch/:stepKey addresses one directly, so a step is a real
            URL somebody can be sent to rather than a state nobody can link to.
            An unknown stepKey falls back to the first step inside LaunchPad
            rather than 404-ing a customer mid-onboarding.

            NO ORGANIZATION ID ON EITHER CUSTOMER ROUTE, and there never will
            be. The customer's workspace is resolved from the session on the
            server; a /launch/:orgId route would be a customer-enumeration
            endpoint wearing a feature's clothes. The staff preview below is
            the one route that names an organization, and it answers to a
            different endpoint with its own staff scoping — it is not this
            route with an id bolted on. */}
        {/* THE INTERNAL PREVIEW — registered BEFORE `/launch/:stepKey`, and
            the only launch route that carries an organization id.

            It is the same component and the same design: an operator must see
            exactly what the customer will see, so a second "staff rendering"
            of onboarding is precisely what this must not be. What differs is
            the endpoint behind it (`/launch-experience/preview/{id}`, which
            composes read-only), a banner saying nobody has been invited, and
            every write in the component turned off.

            IT IS GUARDED THE SAME WAY EVERY OTHER LAUNCH ROUTE IS: this is a
            redirect for anonymous visitors, not authorization. WHO may preview
            WHICH customer is decided server-side — god, or staff of the brand
            that owns the customer — and an id outside the caller's reach 404s
            rather than confirming it exists. It is deliberately NOT wrapped in
            GodModeLayout: God chrome around the customer's page would defeat
            the one thing the preview is for, and it is not gated on god
            either, because the implementation staff who actually run these
            launches are brand staff. */}
        <Route path="/launch/preview/:organizationId"
               element={<LaunchRoute><LaunchBoundary
                   backTo="/god/launches" backLabel="Back to Customer Launches"
                   title="This preview could not be displayed"
                   detail="The customer's onboarding loaded but could not finish drawing. Nothing was changed, saved or sent, and the customer was not contacted."
                 ><LaunchPad /></LaunchBoundary></LaunchRoute>} />
        <Route path="/launch/preview/:organizationId/:stepKey"
               element={<LaunchRoute><LaunchBoundary
                   backTo="/god/launches" backLabel="Back to Customer Launches"
                   title="This preview could not be displayed"
                   detail="The customer's onboarding loaded but could not finish drawing. Nothing was changed, saved or sent, and the customer was not contacted."
                 ><LaunchPad /></LaunchBoundary></LaunchRoute>} />
        <Route path="/launch" element={<LaunchRoute><LaunchBoundary><LaunchPad /></LaunchBoundary></LaunchRoute>} />
        <Route path="/launch/:stepKey" element={<LaunchRoute><LaunchBoundary><LaunchPad /></LaunchBoundary></LaunchRoute>} />
        {/* The family's booking and feedback pages, on the customer's own
            branded host. These are the routes the public-identity resolver
            has been emitting; they reuse the existing booking/survey
            endpoints rather than introducing a second system. */}
        <Route path="/book/:token" element={<BookingPage />} />
        <Route path="/visit-survey/:token" element={<VisitSurvey />} />
        {/* #452: a prospect business books a cleaning walkthrough (acquisition pilot). */}
        <Route path="/walkthrough/:token" element={<WalkthroughPage />} />
        <Route path="/survey/:token" element={<SurveyPage />} />
        {/* Brand-sales meeting confirmation. Same token, same redeem logic as
            the backend HTML page — this one just lives on the brand's host so
            the prospect is not emailed an infrastructure URL. */}
        <Route path="/appointments/confirm/:token" element={<AppointmentConfirmPage />} />
        {/* ── WHOLESALE INVESTOR AND SELLER ROOMS ──
            No ProtectedRoute, on purpose: a cash buyer and a property owner
            have no account in this workspace and must not need one. Each token
            names ONE deal and ONE audience, and the payload is built by a
            server-side whitelist — see app/services/wholesale_publication.py.
            Neither page can widen from its token to anything else. */}
        <Route path="/investor/:token" element={<InvestorRoom />} />
        {/* PRIVATE BUYER DEAL ROOM (#415) - signed-in investors, server-fenced to /investor/* APIs. */}
        <Route path="/investors/*" element={<InvestorPortal />} />
        {/* VOLT MARKETING (#535): public applicant portal; applicants use their own token slot, fenced server-side to /volt/rep/*. */}
        {/* CONSUMER LEADS public website (V4): its own page, outside the VOLT recruiting portal shell. */}
        <Route path="/volt/check-coverage" element={<ConsumerSite />} />
        <Route path="/volt/check-coverage/privacy" element={<ConsumerPrivacy />} />
        <Route path="/volt/optout/:slug" element={<VoltOptOut />} />
        <Route path="/volt/*" element={<VoltPortal />} />
        {/* VOLT OPERATIONS: staff via Program Access; /volt/ops/* re-checks authority on every request. */}
        <Route path="/volt-ops/:orgId/*" element={<ProtectedRoute bare><VoltOps /></ProtectedRoute>} />
        {/* CLIENT GROWTH: staff via its Program Access card; /client-growth/* re-checks access on every request. */}
        <Route path="/client-growth" element={<ProtectedRoute bare><ClientGrowthWorkspace /></ProtectedRoute>} />
        {/* Staff preview of the prospect's form, built from the template; reads no invitation, saves nothing. */}
        <Route path="/client-growth/preview/:templateId" element={<ProtectedRoute bare><GrowthQuestionnairePreview /></ProtectedRoute>} />
        {/* A prospect's private questionnaire: no login, no navigation; the token names one invitation. */}
        <Route path="/growth-plan/:inviteToken" element={<GrowthQuestionnaire />} />
        {/* CONSUMER LEADS - VOLT Marketing's subsidiary, its own workspace; the server decides access. */}
        <Route path="/consumer-leads/:orgId/*" element={<ProtectedRoute bare><ConsumerLeadsWorkspace /></ProtectedRoute>} />
        {/* Connect ChatGPT (#571): handles its own sign-in redirect with ?next= */}
        <Route path="/volt-dev/connect" element={<VoltDevConnect />} />
        <Route path="/my-property/:token" element={<SellerTransaction />} />
        {/* ── CUSTOM COMMERCIAL AGREEMENTS ──
            NO ORGANIZATION ID ON THE CUSTOMER ROUTE, for the same reason the
            Launch Pad takes none: what is behind it is the commercial terms of
            a deal, and an /commercial/:orgId route would be a contract-terms
            enumeration endpoint with a UUID for a lock. The org comes from the
            session on the server.

            The console DOES take an id, because that is its job — and the
            server 404s (never 403s) on an agreement outside the caller's
            brand, so the id cannot be used to discover which ones exist. */}
        <Route path="/commercial" element={<ProtectedRoute><MyCommercial /></ProtectedRoute>} />
        <Route path="/commercial/agreements/:agreementId"
          element={<ProtectedRoute><CommercialConsole /></ProtectedRoute>} />
        <Route path="/cadence-templates" element={<ProtectedRoute requireAdmin><CadenceTemplates /></ProtectedRoute>} />
        <Route path="/org-settings" element={<ProtectedRoute feature="branding_settings" requireAdmin><OrgSettings /></ProtectedRoute>} />
        <Route path="/change-password"
          element={isAuthenticated() ? <ChangePassword forced={mustChangePassword()} /> : <Navigate to="/login" replace />} />
        {/* THE DEMO SUITE — the presenter's surface.

            NOT gated here beyond authentication, and that is deliberate. The
            entitlement is `demo_suite` over a PARTICULAR BRAND, which is a
            path parameter: a route-level guard could only ever answer "does
            this person hold it somewhere", which is a different question and
            the wrong one. Every endpoint behind this screen resolves the real
            answer per request, and the screen renders whatever the server says
            they may present — including, correctly, nothing.

            Registered on its own prefix rather than under /demo, which belongs
            to the APP_ENV=demo console above. */}
        <Route path="/demo-suite" element={
          isAuthenticated() ? <DemoSuite /> : <Navigate to="/login" replace />} />
        <Route path="/demo-suite/:platformId" element={
          isAuthenticated() ? <DemoSuite /> : <Navigate to="/login" replace />} />
        {/* TRAINING. The subject is always the caller — there is no user id in
            this screen or in the endpoints behind it. */}
        <Route path="/training" element={
          isAuthenticated() ? <Training /> : <Navigate to="/login" replace />} />
        <Route path="/training/:pathKey" element={
          isAuthenticated() ? <Training /> : <Navigate to="/login" replace />} />
        {/* Demo Console. Registered in every build; the page itself asks the
            backend which environment answered and renders a plain "not
            available" panel outside the demo — and every control endpoint it
            would call 404s there regardless. Authentication is required, and
            the page additionally refuses anyone who is not a platform owner,
            because Demo Mode does not relax permissions. */}
        <Route path="/demo" element={
          isAuthenticated() ? <DemoConsole /> : <Navigate to="/login" replace />} />
        <Route path="/" element={<DomainHome />} />
        {/* ── Sales Workspace ── brand-sales members; guarded server-side ── */}
        {/* ── MY WORK ── every signed-in brand-sales member ── */}
        <Route path="/sales" element={<SalesRoute><MyDay /></SalesRoute>} />
        {/* One component, two scopes. See the header of MyPipeline.jsx: the
            team board is not a second page, it is this page without the
            personal narrowing. */}
        {/* /sales/pipeline is the simple four-column board (Lane F, #281); the
            original every-stage board is unchanged one level down. */}
        <Route path="/sales/pipeline" element={<SalesRoute><SimplePipeline /></SalesRoute>} />
        <Route path="/sales/pipeline/stages" element={<SalesRoute><MyPipeline scope="mine" /></SalesRoute>} />
        <Route path="/sales/follow-ups" element={<SalesRoute><FollowUps /></SalesRoute>} />
        <Route path="/sales/leads/:oppId" element={<SalesRoute><LeadDetails /></SalesRoute>} />
        <Route path="/sales/book" element={<SalesRoute><BookDemo /></SalesRoute>} />
        <Route path="/sales/appointments" element={<SalesRoute><SalesAppointments /></SalesRoute>} />
        <Route path="/sales/my-results" element={<SalesRoute><MyResults /></SalesRoute>} />
        <Route path="/sales/prospects" element={<SalesRoute><Prospects /></SalesRoute>} />
        <Route path="/sales/availability" element={<SalesRoute><MyAvailability /></SalesRoute>} />
        <Route path="/sales/onboarding" element={<SalesRoute><SalesImplementations /></SalesRoute>} />
        {/* Selling an add-on or a service to a customer they already sold.
            SalesRoute is convenience only: /sales/catalog/* re-checks that
            this seller sells for this customer's brand, so typing another
            brand's org id gets a 404 rather than a screen. */}
        <Route path="/sales/customers/:orgId/catalogue" element={<SalesRoute><SellCatalogue /></SalesRoute>} />
        <Route path="/sales/opportunities/:oppId" element={<SalesRoute><OpportunityDetail /></SalesRoute>} />
        <Route path="/sales/opportunities/:oppId/quote" element={<SalesRoute><DealQuote /></SalesRoute>} />
        <Route path="/sales/team" element={<SalesRoute><TeamAvailability /></SalesRoute>} />

        {/* ── MY TEAM ── manager surfaces ──
            SalesRoute only checks that someone is signed in. Every route below
            is gated server-side — /sales/manager/* by require_sales_manager,
            the team calendar by a scope check inside the endpoint — so a rep
            who types one of these URLs gets a refusal from the API, or their
            own data, never somebody else's. The nav hides them; the server
            enforces them. Those are two different jobs and both are done. */}
        <Route path="/sales/manager" element={<SalesRoute><ManagerCommand /></SalesRoute>} />
        {/* Compensation. SalesRoute is convenience only — /sales/compensation/*
            is gated server-side by manager scope, and settlement by platform
            finance authority, so a rep who types either URL gets a 403 rather
            than a screen. My Compensation is scoped to the caller's own token
            and takes no payee parameter at all. */}
        <Route path="/sales/compensation" element={<SalesRoute><SalesShell title="Team Compensation"><CompensationCommand embedded intro /></SalesShell></SalesRoute>} />
        <Route path="/sales/pricing" element={<SalesRoute><SalesShell title="Pricing & Plans"><PricingPlans /></SalesShell></SalesRoute>} />
        <Route path="/sales/my-compensation" element={<SalesRoute><MyCompensation /></SalesRoute>} />
        <Route path="/sales/calendar" element={<SalesRoute><TeamCalendar /></SalesRoute>} />
        <Route path="/sales/team-pipeline" element={<SalesRoute><MyPipeline scope="team" /></SalesRoute>} />
        <Route path="/sales/proposals" element={<SalesRoute><TeamProposals /></SalesRoute>} />
        {/* The demo queue and the build workspace. `/sales/demos` is the list
            of individual jobs behind the "Demos to build" count;
            `/sales/demo-build/:oppId` is where one of them is actually built.
            Same record and same authority as the deal — a demo is a stage on
            the opportunity, not a thing of its own. */}
        <Route path="/sales/demos" element={<SalesRoute><DemoQueue /></SalesRoute>} />
        <Route path="/sales/demo-requests" element={<SalesRoute><SalesShell title="Custom Demo Requests"><DemoRequests /></SalesShell></SalesRoute>} />
        <Route path="/sales/demo-build/:oppId" element={<SalesRoute><DemoBuild /></SalesRoute>} />
        <Route path="/sales/salespeople" element={<SalesRoute><Salespeople /></SalesRoute>} />
        <Route path="/leads" element={<ProtectedRoute feature="leads"><Leads /></ProtectedRoute>} />
        <Route path="/leads/:leadId" element={<ProtectedRoute><LeadDetail /></ProtectedRoute>} />
        <Route path="/contacts" element={<ProtectedRoute feature="imports" requireAdmin><Contacts /></ProtectedRoute>} />
        {/* #470 Stage D: the old batch list is retired; Import Center lists every import. */}
        <Route path="/import-batches" element={<Navigate to="/imports" replace />} />
        <Route path="/import-batches/:batchId" element={<ProtectedRoute requireAdmin><ImportBatchReview /></ProtectedRoute>} />
        <Route path="/imports" element={<ProtectedRoute feature="imports" requireAdmin><ImportLedger /></ProtectedRoute>} />
        {/* #470 Stage B: choose the destination first; Sales and Acquisition business imports. Server checks access. */}
        <Route path="/imports/start" element={<ProtectedRoute bare><ImportDestinations /></ProtectedRoute>} />
        <Route path="/imports/sales" element={<ProtectedRoute bare><BusinessImport mode="sales" /></ProtectedRoute>} />
        <Route path="/imports/acquisition" element={<ProtectedRoute bare><BusinessImport mode="acquisition" /></ProtectedRoute>} />
        <Route path="/imports/new" element={<ProtectedRoute feature="imports" requireAdmin><ImportWizard /></ProtectedRoute>} />
        <Route path="/imports/:batchId" element={<ProtectedRoute feature="imports" requireAdmin><ImportWizard /></ProtectedRoute>} />
        <Route path="/replies" element={<ProtectedRoute><Replies /></ProtectedRoute>} />
        <Route path="/conversation-queue" element={<ProtectedRoute><ConversationQueue /></ProtectedRoute>} />
        <Route path="/cadence" element={<ProtectedRoute feature="cadences"><Cadence /></ProtectedRoute>} />
        <Route path="/email-queue" element={<ProtectedRoute feature="email"><EmailQueue /></ProtectedRoute>} />
        <Route path="/activity" element={<ProtectedRoute><Activity /></ProtectedRoute>} />
        {/* Family Service Center - appointments & visits (booking links in the lead scope). */}
        <Route path="/appointments" element={<ProtectedRoute><Appointments /></ProtectedRoute>} />
        {/* A configured workflow screen. Deliberately NOT feature-gated: a
            view only ever shows records the reader can already reach through
            Leads, so gating it would hide a screen from somebody who can see
            the same rows by another door. An unknown key renders the page's
            own "not switched on" state rather than a 404 route. */}
        <Route path="/rate-requests" element={<ProtectedRoute feature="leads"><RateRequests /></ProtectedRoute>} />
        <Route path="/energy/follow-up" element={<ProtectedRoute feature="leads"><FollowUpQueues /></ProtectedRoute>} />
        <Route path="/energy/renewals" element={<ProtectedRoute feature="leads"><RenewalsQueues /></ProtectedRoute>} />
        <Route path="/energy/move-concierge" element={<ProtectedRoute feature="leads"><MoveConcierge /></ProtectedRoute>} />
        <Route path="/energy/suppliers" element={<ProtectedRoute feature="leads"><Suppliers /></ProtectedRoute>} />
        <Route path="/view/rate-requests" element={<Navigate to="/rate-requests" replace />} />
        <Route path="/view/:viewKey" element={<ProtectedRoute><WorkspaceView /></ProtectedRoute>} />
        <Route path="/workqueue" element={<ProtectedRoute><WorkQueue /></ProtectedRoute>} />
        {/* RoofingShell checks /roofing-ops/status against the CURRENT workspace.
             Avoid using cached branding for a client-side feature rejection:
             the previous workspace may be SCI while switching to Roofing.
             /roofing-ops enforces membership and explicit roofing_program server-side. */}
        {/* JewelryShell checks /jewelry-ops/status against the CURRENT workspace;
             /jewelry-ops enforces membership and explicit jewelry_program server-side. */}
        <Route path="/program/jewelry" element={<ProtectedRoute bare><JewelryShell /></ProtectedRoute>}>
          <Route index element={<JewelryDashboard />} />
          <Route path="customers" element={<JewelryCustomers />} />
          <Route path="customers/:id" element={<JewelryCustomer />} />
          <Route path="appointments" element={<JewelryAppointments />} />
          <Route path="campaigns" element={<JewelryCampaigns />} />
          <Route path="inventory" element={<JewelryInventory />} />
          <Route path="reports" element={<JewelryReports />} />
          <Route path="receptionist" element={<JewelryReceptionist />} />
          <Route path="settings" element={<JewelrySettings />} />
        </Route>
        <Route path="/program/roofing" element={<ProtectedRoute bare><RoofingShell /></ProtectedRoute>}>
          <Route index element={<RoofingMission />} />
          <Route path="queue" element={<RoofingQueue />} />
          <Route path="conversations" element={<RoofingConversations />} />
          <Route path="inspections" element={<RoofingInspections />} />
          <Route path="inspections/:id" element={<RoofingInspectionWorkspace />} />
          <Route path="inspections/:id/report" element={<RoofingInspectionReport />} />
          <Route path="performance" element={<RoofingPerformance />} />
          <Route path="pipeline" element={<RoofingPipeline />} />
          <Route path="leads" element={<RoofingLeads />} />
          <Route path="homeowners/:leadId" element={<RoofingHomeowner />} />
          <Route path="settings" element={<RoofingSettings />} />
        </Route>
        {/* Insurance retention workspace (Issue #499). /agency/retention enforces the
             `insurance_agency` feature, the workspace's retention setting and every scope. */}
        <Route path="/agency-invite" element={<InsAcceptInvite />} />
        <Route path="/program/insurance" element={<ProtectedRoute bare><InsuranceShell /></ProtectedRoute>}>
          <Route index element={<InsDashboard />} />
          <Route path="renewals" element={<InsRenewals />} />
          <Route path="clients" element={<InsClients />} />
          <Route path="conversations" element={<InsConversations />} />
          <Route path="appointments" element={<InsAppointments />} />
          <Route path="team" element={<InsTeamAccess />} />
          <Route path="me" element={<InsMySettings />} />
          <Route path="reports" element={<InsReports />} />
          <Route path="automation" element={<InsAutomation />} />
          <Route path="import" element={<InsImport />} />
          <Route path="settings" element={<InsSettings />} />
        </Route>
        {/* Restland BookIT: the server decides who may open it on every call. */}
        <Route path="/program/restland-bookit/*" element={<ProtectedRoute bare><RestlandBookit /></ProtectedRoute>} />
        {/* EvoSys BookIt program: /sales/evosys/* admits only the EvoSys Pro sales team. */}
        <Route path="/program/evosys-sales" element={<ProtectedRoute bare><EvsShell /></ProtectedRoute>}>
          <Route index element={<EvsInbox />} />
          <Route path="leads" element={<EvsLeads />} />
          <Route path="leads/:id" element={<EvsLead />} />
          <Route path="conversations" element={<EvsInbox />} />
          <Route path="outreach" element={<EvsOutreach />} />
          <Route path="appointments" element={<EvsCallsList />} />
          <Route path="appointments/calendar" element={<EvsCallsCalendar />} />
          <Route path="appointments/new" element={<EvsNewCall />} />
          <Route path="appointments/settings" element={<EvsCallsSettings />} />
          <Route path="appointments/:id" element={<EvsCallDetail />} />
          <Route path="results" element={<EvsResults />} />
        </Route>
        <Route path="/program/evosys-business-development" element={<ProtectedRoute bare><BdShell /></ProtectedRoute>}>
          <Route index element={<BdToday />} />
          <Route path="leads" element={<BdLeads />} />
          <Route path="leads/:id" element={<BdLead />} />
          <Route path="conversations" element={<BdConversations />} />
          <Route path="outreach" element={<BdOutreach />} />
          <Route path="outreach/:id" element={<BdCampaign />} />
          <Route path="appointments" element={<BdAppointments />} />
          <Route path="results" element={<BdResults />} />
        </Route>
        {/* Managed client acquisition (Issue #452). /acquisition enforces membership,
             explicit client_acquisition and cleaning identity server-side. */}
        <Route path="/program/acquisition" element={<ProtectedRoute bare><AcquisitionShell /></ProtectedRoute>}>
          <Route index element={<AcqHome />} />
          <Route path="setup" element={<AcqSetup />} />
          <Route path="prospects" element={<AcqProspects />} />
          <Route path="prospects/:id" element={<AcqProspect />} />
          <Route path="appointments" element={<AcqAppointments />} />
          <Route path="appointments/:id" element={<AcqProspect />} />
          <Route path="results" element={<AcqResults />} />
          <Route path="settings" element={<AcqSettings />} />
          <Route path="feedback" element={<AcqFeedback />} />
          <Route path="estimates" element={<AcqEstimates />} />
          <Route path="ops/overview" element={<SvcOverview />} />
          <Route path="ops/customers" element={<SvcCustomers />} />
          <Route path="ops/jobs" element={<SvcJobs />} />
          <Route path="ops/jobs/:id" element={<SvcJob />} />
          <Route path="ops/schedule" element={<SvcSchedule />} />
          <Route path="ops/team" element={<SvcTeam />} />
          <Route path="ops/history" element={<SvcHistory />} />
          <Route path="ops/invoices" element={<SvcInvoices />} />
        </Route>
        {/* Field workers and the company's own customers: simple, phone-first views. */}
        <Route path="/program/acquisition/work" element={<ProtectedRoute bare><SvcWorkerHome /></ProtectedRoute>} />
        <Route path="/program/acquisition/work/jobs/:id" element={<ProtectedRoute bare><SvcWorkerJob /></ProtectedRoute>} />
        <Route path="/program/acquisition/customer" element={<ProtectedRoute bare><SvcBuyer /></ProtectedRoute>} />
        <Route path="/acquisition-ops" element={<ProtectedRoute bare><AcqOps /></ProtectedRoute>}>
          <Route index element={<AcqOpsHome />} />
          <Route path="client-dashboard" element={<AcqOpsHome />} />
          <Route path="onboarding" element={<AcqOpsOnboarding />} />
          <Route path="discovery" element={<AcqOpsDiscovery />} />
          <Route path="prospects" element={<AcqOpsProspects />} />
          <Route path="outreach" element={<AcqOpsOutreach />} />
          <Route path="responses" element={<AcqOpsResponses />} />
          <Route path="appointments" element={<AcqOpsAppointments />} />
          <Route path="pipeline" element={<AcqOpsPipeline />} />
          <Route path="health" element={<AcqOpsHealth />} />
          <Route path="settings" element={<AcqOpsSettings />} />
          <Route path="service-ops" element={<AcqOpsServiceOps />} />
          <Route path="import" element={<PlatformPoolImport />} />
          <Route path="harvey" element={<AcqOpsHarvey />} />
          <Route path="master" element={<AcqOpsMaster />} />
          <Route path="research" element={<AcqOpsResearch />} />
          <Route path="assignments" element={<AcqOpsAssign />} />
          <Route path="clients" element={<AcqOpsClients />} />
          <Route path="reporting" element={<AcqOpsReporting />} />
          <Route path="activity" element={<AcqOpsActivity />} />
          <Route path="followups" element={<AcqOpsFollowUps />} />
          <Route path="calendar" element={<AcqOpsCalendar />} />
        </Route>
        <Route path="/roofing" element={<RoofingLanding />} />
        {/* PUBLIC interactive demo - fictional data only, no login, no Roofing API. */}
        <Route path="/roofing/demo/*" element={<RoofingDemo />} />
        <Route path="/program/import" element={<Navigate to="/program/import/new" replace />} />
        <Route path="/program/import/new" element={<ProtectedRoute bare><SciImportEntry /></ProtectedRoute>} />
        <Route path="/program/import/:batchId" element={<ProtectedRoute bare><SciImportEntry /></ProtectedRoute>} />
        <Route path="/program/incident/:incidentId" element={<IncidentEntry />} />
        <Route path="/program/live" element={<ProtectedRoute bare><ProgramLive /></ProtectedRoute>} />
        <Route path="/program/command" element={<Navigate to="/program/live" replace />} />
        <Route path="/program" element={<ProtectedRoute bare><ProgramEntry /></ProtectedRoute>} />
        <Route path="/auto-send" element={<ProtectedRoute><AutoSendQueue /></ProtectedRoute>} />
        <Route path="/reports" element={<ProtectedRoute feature="reports" requireAdmin><Reports /></ProtectedRoute>} />
        <Route path="/campaigns" element={<ProtectedRoute feature="campaigns" requireAdmin><CampaignBuilder /></ProtectedRoute>} />
        <Route path="/admin" element={<ProtectedRoute feature="master_dashboard" requireAdmin><Admin /></ProtectedRoute>} />
        <Route path="/users" element={<ProtectedRoute feature="users" requireAdmin><Users /></ProtectedRoute>} />
        <Route path="/users/:userId" element={<ProtectedRoute requireAdmin><UserDetail /></ProtectedRoute>} />
        {/* NOT requireAdmin. compliance_router.py says so in its own comments:
            GET /suppression-list is require_tenant_user ("ALL users can
            view") and POST /suppression-list is "ALL users can add". Only
            permanent-dnc and delete require_admin, and Compliance.jsx
            already hides both behind isAdmin — it even renders an
            explanation for non-admins that this route guard made dead
            code. An advisor must be able to see who not to contact. */}
        <Route path="/compliance" element={<ProtectedRoute feature="compliance"><Compliance /></ProtectedRoute>} />
        <Route path="/audit-log" element={<ProtectedRoute feature="audit_log" requireAdmin><AuditLog /></ProtectedRoute>} />
        <Route path="/system-health" element={<ProtectedRoute><SystemHealth /></ProtectedRoute>} />
        {/* Help & Support. Deliberately NOT behind requireAdmin or a feature
            gate: the person who notices the product is broken is whoever was
            using it, and a customer whose plan is missing a flag must still
            be able to tell us. */}
        <Route path="/help" element={<ProtectedRoute><HelpSupport /></ProtectedRoute>} />
        <Route path="/lead-cleanup" element={<ProtectedRoute feature="lead_cleanup" requireAdmin><LeadCleanup /></ProtectedRoute>} />
        <Route path="/settings" element={<ProtectedRoute><Settings /></ProtectedRoute>} />
        <Route path="/templates" element={<ProtectedRoute requireAdmin><Templates /></ProtectedRoute>} />
        {/* requireAdmin mirrors the server exactly: every admin endpoint in
            proposal_router.py depends on require_admin, and each one scopes
            the query to the caller's organization_id. This guard is not the
            authorization — it only stops the UI opening a door onto a 403. */}
        <Route path="/proposals" element={<ProtectedRoute requireAdmin><Proposals /></ProtectedRoute>} />
        <Route path="/proposals/:proposalId" element={<ProtectedRoute requireAdmin><ProposalEditor /></ProtectedRoute>} />
        <Route path="/provision-client" element={<ProtectedRoute requireSuperAdmin><ProvisionClient /></ProtectedRoute>} />
        <Route path="/pipeline" element={<ProtectedRoute><Pipeline /></ProtectedRoute>} />
        {/* WHOLESALE REAL ESTATE. The deal route is registered after the two
            list routes so "properties" and "buyers" are never read as a deal
            id — the same ordering note the AI team routes below carry. NOT
            requireAdmin: an acquisitions person who is not an org admin is
            exactly who works these screens all day, and every endpoint behind
            them resolves the workspace from the caller's own context. */}
        {/* MAX LIFE COMMAND — /agency/* (feature `insurance_agency`; server answers 402 without it). */}
        <Route path="/agency" element={<ProtectedRoute feature="insurance_agency"><AgencyCommandCenter /></ProtectedRoute>} />
        <Route path="/agency/opportunities" element={<ProtectedRoute feature="insurance_agency"><AgencyOpportunityCenter /></ProtectedRoute>} />
        <Route path="/agency/prospects" element={<ProtectedRoute feature="insurance_agency"><AgencyProspects /></ProtectedRoute>} />
        <Route path="/agency/prospects/:prospectId" element={<ProtectedRoute feature="insurance_agency"><AgencyProspectDetail /></ProtectedRoute>} />
        <Route path="/agency/distribution" element={<ProtectedRoute feature="insurance_agency"><AgencyDistribution /></ProtectedRoute>} />
        <Route path="/agency/conversations" element={<ProtectedRoute feature="insurance_agency"><AgencyConversations /></ProtectedRoute>} />
        <Route path="/agency/appointments" element={<ProtectedRoute feature="insurance_agency"><AgencyAppointments /></ProtectedRoute>} />
        <Route path="/agency/appointments/:appointmentId" element={<ProtectedRoute feature="insurance_agency"><AgencyAppointments /></ProtectedRoute>} />
        <Route path="/agency/applications" element={<ProtectedRoute feature="insurance_agency"><AgencyApplications /></ProtectedRoute>} />
        <Route path="/agency/applications/:applicationId" element={<ProtectedRoute feature="insurance_agency"><AgencyApplicationDetail /></ProtectedRoute>} />
        <Route path="/agency/policies" element={<ProtectedRoute feature="insurance_agency"><AgencyPolicies /></ProtectedRoute>} />
        <Route path="/agency/policies/:policyId" element={<ProtectedRoute feature="insurance_agency"><AgencyPolicies /></ProtectedRoute>} />
        <Route path="/agency/recruits" element={<ProtectedRoute feature="insurance_agency"><AgencyRecruiting /></ProtectedRoute>} />
        <Route path="/agency/recruits/:recruitId" element={<ProtectedRoute feature="insurance_agency"><AgencyRecruiting /></ProtectedRoute>} />
        <Route path="/agency/agents" element={<ProtectedRoute feature="insurance_agency"><AgencyAgents /></ProtectedRoute>} />
        <Route path="/agency/agents/:agentId" element={<ProtectedRoute feature="insurance_agency"><AgencyAgents /></ProtectedRoute>} />
        <Route path="/agency/intelligence" element={<ProtectedRoute feature="insurance_agency"><AgencyIntelligence /></ProtectedRoute>} />
        <Route path="/wholesale" element={<ProtectedRoute feature="wholesale_real_estate"><WholesaleCommand /></ProtectedRoute>} />
        <Route path="/wholesale/properties" element={<ProtectedRoute feature="wholesale_real_estate"><WholesaleProperties /></ProtectedRoute>} />
        {/* Phase 7.2: focused views of Deal Operations - the same real deals, filtered to where they are. */}
        <Route path="/wholesale/closing" element={<ProtectedRoute feature="wholesale_real_estate"><DealOperationsClosing /></ProtectedRoute>} />
        <Route path="/wholesale/dispositions" element={<ProtectedRoute feature="wholesale_real_estate"><DealOperationsDispositions /></ProtectedRoute>} />
        <Route path="/wholesale/buyers" element={<ProtectedRoute feature="wholesale_real_estate"><WholesaleBuyers /></ProtectedRoute>} />
        <Route path="/wholesale/deal-room" element={<ProtectedRoute feature="wholesale_real_estate"><DealRoomManage /></ProtectedRoute>} />
        <Route path="/wholesale/deal-room/:view" element={<ProtectedRoute feature="wholesale_real_estate"><DealRoomManage /></ProtectedRoute>} />
        <Route path="/wholesale/buyers/buy-boxes" element={<ProtectedRoute feature="wholesale_real_estate"><BuyBoxesPage /></ProtectedRoute>} />
        <Route path="/wholesale/exceptions" element={<ProtectedRoute feature="wholesale_real_estate"><WholesaleExceptions /></ProtectedRoute>} />
        <Route path="/wholesale/callbacks" element={<ProtectedRoute feature="wholesale_real_estate"><CallbackCenter /></ProtectedRoute>} />
            <Route path="/wholesale/team" element={<ProtectedRoute feature="wholesale_real_estate"><WholesaleTeam /></ProtectedRoute>} />
            <Route path="/wholesale/appointments" element={<ProtectedRoute feature="wholesale_real_estate"><WholesaleAppointments /></ProtectedRoute>} />
            <Route path="/wholesale/board" element={<ProtectedRoute feature="wholesale_real_estate"><WholesaleTeamBoard /></ProtectedRoute>} />
            <Route path="/wholesale/canvass" element={<ProtectedRoute feature="wholesale_real_estate"><WholesaleCanvass /></ProtectedRoute>} />
            <Route path="/wholesale/calculator" element={<ProtectedRoute feature="wholesale_real_estate"><WholesaleCalculator /></ProtectedRoute>} />
        <Route path="/wholesale/pilot" element={<ProtectedRoute feature="wholesale_real_estate"><PilotControls /></ProtectedRoute>} />
        <Route path="/wholesale/funding" element={<ProtectedRoute feature="wholesale_real_estate"><WholesaleFundingPartners /></ProtectedRoute>} />
        <Route path="/wholesale/settings" element={<ProtectedRoute feature="wholesale_real_estate" requireAdmin><WholesaleSettings /></ProtectedRoute>} />
        <Route path="/wholesale/deals/:dealId" element={<ProtectedRoute feature="wholesale_real_estate"><WholesaleDeal /></ProtectedRoute>} />
        {/* Phase 7 EvoSense — discovery before a deal exists. */}
        <Route path="/wholesale/evosense" element={<ProtectedRoute feature="wholesale_real_estate"><EvoCommand /></ProtectedRoute>} />
        <Route path="/wholesale/evosense/inbox" element={<ProtectedRoute feature="wholesale_real_estate"><EvoInbox /></ProtectedRoute>} />
        <Route path="/wholesale/portfolios" element={<ProtectedRoute feature="wholesale_real_estate"><PortfolioList /></ProtectedRoute>} />
        <Route path="/wholesale/portfolios/:id" element={<ProtectedRoute feature="wholesale_real_estate"><PortfolioDetail /></ProtectedRoute>} />
        <Route path="/wholesale/evosense/overlooked" element={<ProtectedRoute feature="wholesale_real_estate"><OpportunityRadar /></ProtectedRoute>} />
        <Route path="/wholesale/land-partners" element={<ProtectedRoute feature="wholesale_real_estate"><LandPartners /></ProtectedRoute>} />
        <Route path="/wholesale/farm-ranch" element={<ProtectedRoute feature="wholesale_real_estate"><FarmRanch /></ProtectedRoute>} />
        <Route path="/wholesale/evosense/property/:propertyId" element={<ProtectedRoute feature="wholesale_real_estate"><EvoProperty /></ProtectedRoute>} />
        <Route path="/wholesale/evosense/strategies" element={<ProtectedRoute feature="wholesale_real_estate"><EvoStrategies /></ProtectedRoute>} />
        <Route path="/wholesale/evosense/strategies/:strategyId" element={<ProtectedRoute feature="wholesale_real_estate"><EvoStrategyBuilder /></ProtectedRoute>} />
        <Route path="/wholesale/evosense/controls" element={<ProtectedRoute feature="wholesale_real_estate"><EvoControls /></ProtectedRoute>} />
        <Route path="/wholesale/evosense/lists/:kind" element={<ProtectedRoute feature="wholesale_real_estate"><EvoCohort /></ProtectedRoute>} />
        <Route path="/wholesale/foreclosures" element={<ProtectedRoute feature="wholesale_real_estate"><ForeclosureCenter /></ProtectedRoute>} />
        {/* My Deal Room: a rail group's landing page, and Acquisition Command's activity & system health view. */}
        <Route path="/wholesale/hub/:group" element={<ProtectedRoute feature="wholesale_real_estate"><WholesaleGroupHub /></ProtectedRoute>} />
        <Route path="/wholesale/evosense/activity" element={<ProtectedRoute feature="wholesale_real_estate"><EvoActivity /></ProtectedRoute>} />
        <Route path="/ai-hub" element={<ProtectedRoute><AIHub /></ProtectedRoute>} />
        {/* AI WORKFORCE — ONE FRONT DOOR (Lane F, #5). Every customer reaches
            the whole product from /ai-workforce: SET UP | WORKING | NEEDS YOU
            | RESULTS. Not requireAdmin: advisors watch work and clear
            handoffs too; every button that changes anything is admin-only on
            the server (require_admin + require_not_observation) and the page
            hides it from anyone the server would refuse. No organization id in
            any path: the workspace comes from the caller's own context.

            The older list pages redirect into the matching tab, so bookmarks
            keep working. Their detailed screens stay reachable as advanced
            views (no functionality removed), and every detail route is
            registered after its list so a list is never read as an id. */}
        <Route path="/ai-workforce" element={<ProtectedRoute><AIWorkforceHome /></ProtectedRoute>} />
        <Route path="/ai-workforce/advanced" element={<ProtectedRoute requireAdmin><AIWorkforce /></ProtectedRoute>} />
        <Route path="/ai-workforce/team" element={<ProtectedRoute><AITeam /></ProtectedRoute>} />
        <Route path="/ai-workforce/command" element={<ProtectedRoute><AIWorkforceCommand /></ProtectedRoute>} />
        <Route path="/ai-team" element={<Navigate to="/ai-workforce?tab=working" replace />} />
        <Route path="/ai-team/:employeeId" element={<ProtectedRoute><AIEmployeeDetail /></ProtectedRoute>} />
        <Route path="/ai-workforce-command" element={<Navigate to="/ai-workforce?tab=needs" replace />} />
        <Route path="/ai-workforce-command/:employeeId" element={<ProtectedRoute><AIWorkforceEmployee /></ProtectedRoute>} />
        {/* NOT requireAdmin. app/routers/availability_router.py scopes every
            endpoint to the calling advisor (_assert_can_read_advisor,
            _resolve_advisor) and requires no admin role — this is where an
            FSA sets their OWN hours. Availability.jsx already gates its
            team-wide section behind its own isAdmin check, which the route
            guard made unreachable. */}
        <Route path="/availability" element={<ProtectedRoute feature="availability"><Availability /></ProtectedRoute>} />
        <Route path="/crm" element={<ProtectedRoute feature="crm" requireAdmin><CRM /></ProtectedRoute>} />
        <Route path="/crm-connectors" element={<ProtectedRoute feature="crm_connectors" requireAdmin><CRMIntegration /></ProtectedRoute>} />
        <Route path="/tier-definitions" element={<ProtectedRoute feature="tier_config" requireAdmin><TierDefinitions /></ProtectedRoute>} />
        <Route path="/10dlc" element={<ProtectedRoute requireAdmin><DLCRegistration /></ProtectedRoute>} />
        <Route path="/fiber-capture" element={<ProtectedRoute><FiberLeadCapture /></ProtectedRoute>} />
        {/* Three /leads/ calls and nothing else — see the matching note on the
            nav item. The route must agree with the sidebar that hides it. */}
        <Route path="/re-engagement" element={<ProtectedRoute feature="leads"><ReEngagement /></ProtectedRoute>} />
        <Route path="/orgs" element={<ProtectedRoute requireSuperAdmin><OrgManager /></ProtectedRoute>} />
        <Route path="/billing" element={<ProtectedRoute requireAdmin><Billing /></ProtectedRoute>} />
        {/* ══════════════════════════════════════════════════════════════
            LEAD SCRAPER — A BACK-OFFICE TOOL, IN THE BACK-OFFICE SHELL.
            ══════════════════════════════════════════════════════════════

            It was god-only already, but it rendered inside the TENANT Layout,
            so entering a customer first made it present itself as
            "AdvisorFlow → EvoSys Pro → Restland Cemetery and Funeral Home" —
            a platform acquisition tool wearing a customer's name. Worse, the
            API client was sending that customer's X-Org-Override with its
            requests, so the scraper's idea of "my organization" really was
            Restland.

            It now renders in GodModeLayout at a /god path, which classifies as
            PLATFORM: no override is sent, and the authority bar says PLATFORM
            rather than naming a customer. Importing INTO a customer is still
            possible and is now an explicit, visible destination choice.

            /scraper is kept as a redirect so old links and bookmarks land in
            the right place instead of 404-ing. */}
        <Route path="/god/lead-scraper" element={<GodRoute><GodModeLayout><LeadScraper /></GodModeLayout></GodRoute>} />
        <Route path="/scraper" element={<Navigate to="/god/lead-scraper" replace />} />
        {/* ── Executive Suite routes ── brand-scoped, read-only.
               ExecutiveSuite wraps every child in the executive shell and
               verifies the brand_executive grant server-side. If the check
               fails it renders its own access-denied screen — no tenant data,
               no owner controls, no cross-brand visibility ever reaches here. */}
        <Route path="/executive" element={<ExecutiveRoute><Navigate to="/executive/command-center" replace /></ExecutiveRoute>} />
        <Route path="/executive/command-center" element={<ExecutiveRoute><ExecutiveSuite><ExecutiveCommandCenter /></ExecutiveSuite></ExecutiveRoute>} />
        {/* PORTFOLIO AND HEALTH ARE ONE PAGE, not two.
            They were separate because they were separate endpoints. They are
            the same set of organizations described the same way, so splitting
            them meant an executive had to know which of two lists to open to
            answer one question. Health is now a column and a filter on the
            portfolio, and /executive/customer-health redirects here so old
            links, bookmarks and the previous nav all land somewhere real. */}
        <Route path="/executive/organizations" element={<ExecutiveRoute><ExecutiveSuite><ExecutivePortfolio /></ExecutiveSuite></ExecutiveRoute>} />
        <Route path="/executive/customer-health" element={<Navigate to="/executive/organizations" replace />} />
        <Route path="/executive/revenue" element={<ExecutiveRoute><ExecutiveSuite><ExecutiveRevenue /></ExecutiveSuite></ExecutiveRoute>} />
        <Route path="/executive/team" element={<ExecutiveRoute><ExecutiveSuite><ExecutiveTeam /></ExecutiveSuite></ExecutiveRoute>} />
        {/* THE ORGANIZATION DRILL-DOWN — an executive performance view, not the
            customer workspace with its controls hidden. See
            ExecutiveOrgPerformance.jsx for why that distinction is the whole
            point of this page.
            org_id comes from the URL path only — never from
            current_user.organization_id, and never from a stale org override.
            The endpoint behind it is require_brand_executive + platform
            isolated, so a forged id in the URL is a 404 rather than a leak. */}
        <Route path="/executive/organizations/:orgId/view" element={<ExecutiveRoute><ExecutiveSuite><ExecutiveOrgPerformance /></ExecutiveSuite></ExecutiveRoute>} />
        <Route path="/executive/workspace" element={<ExecutiveRoute><ExecutiveSuite><ExecutiveWorkspace /></ExecutiveSuite></ExecutiveRoute>} />
        <Route path="/executive/workspace/:itemId" element={<ExecutiveRoute><ExecutiveSuite><ExecutiveWorkspaceItem /></ExecutiveSuite></ExecutiveRoute>} />
        {/* ── God Mode routes ── */}
        {/* J.A.R.V.I.S. - owner-only voice assistant, full screen so it works on the phone too.
            Who gets in is the SERVER's answer (/jarvis/access: God Mode or the owner's
            platform login); anyone else sees not-found and every /jarvis call is refused. */}
        <Route path="/jarvis" element={<ProtectedRoute bare><Jarvis /></ProtectedRoute>} />
        <Route path="/god" element={<GodRoute><GodModeLayout><GodCommandCenter /></GodModeLayout></GodRoute>} />
        <Route path="/god/organizations" element={<GodRoute><GodModeLayout><GodOrganizations /></GodModeLayout></GodRoute>} />
        <Route path="/god/entitlements" element={<GodRoute><GodModeLayout><FeatureEntitlements /></GodModeLayout></GodRoute>} />
        <Route path="/god/sales-operations" element={<GodRoute><GodModeLayout><GodSalesOps /></GodModeLayout></GodRoute>} />
        <Route path="/god/client-growth" element={<GodRoute><GodModeLayout><GodClientGrowth /></GodModeLayout></GodRoute>} />
        <Route path="/god/brands/:brandId" element={<GodRoute><GodModeLayout><GodBrandDetail /></GodModeLayout></GodRoute>} />
        <Route path="/god/provision/:oppId" element={<GodRoute><GodModeLayout><GodProvision /></GodModeLayout></GodRoute>} />
        <Route path="/god/implementations" element={<GodRoute><GodModeLayout><GodImplementations /></GodModeLayout></GodRoute>} />
        <Route path="/god/implementations/:implId" element={<GodRoute><GodModeLayout><GodImplementationDetail /></GodModeLayout></GodRoute>} />
        <Route path="/god/customers" element={<GodRoute><GodModeLayout><GodCustomers /></GodModeLayout></GodRoute>} />
        <Route path="/god/opportunities" element={<GodRoute><GodModeLayout><GodOpportunities /></GodModeLayout></GodRoute>} />
        <Route path="/god/proposals" element={<GodRoute><GodModeLayout><GodProposals /></GodModeLayout></GodRoute>} />
        <Route path="/god/meetings" element={<GodRoute><GodModeLayout><GodMeetings /></GodModeLayout></GodRoute>} />
        {/* Platform overview is where the owner lands with NO customer selected.
            "new" is a static segment so React Router ranks it above :orgId. */}
        <Route path="/god/platform" element={<GodRoute><GodModeLayout><PlatformOverview /></GodModeLayout></GodRoute>} />
        <Route path="/god/customers/new" element={<GodRoute><GodModeLayout><CustomerCreate /></GodModeLayout></GodRoute>} />
        {/* Customer 360 first: React Router ranks a static final segment above
            a bare param, but registering it here keeps the intent obvious. */}
        <Route path="/god/customers/:orgId/360" element={<GodRoute><GodModeLayout><Customer360 /></GodModeLayout></GodRoute>} />
        <Route path="/god/customers/:orgId" element={<GodRoute><GodModeLayout><CustomerDetail /></GodModeLayout></GodRoute>} />
        <Route path="/god/audit" element={<GodRoute><GodModeLayout><GodControlAudit /></GodModeLayout></GodRoute>} />
        {/* EXECUTIVE ACCESS — which customers each executive oversees.
            Executive visibility was brand-wide with no organization dimension
            and no management screen anywhere. Registered before the /god/*
            catch-all, or it would silently render the Command Center. */}
        <Route path="/god/executive-access" element={<GodRoute><GodModeLayout><GodExecutiveAccess /></GodModeLayout></GodRoute>} />
        {/* Pricing floors and compensation plans. GodRoute here is convenience
            only — every endpoint behind it is require_god, so a typed URL is
            refused by the server rather than by the absence of a link. */}
        <Route path="/god/pricing" element={<GodRoute><GodModeLayout><GodPricingCompensation /></GodModeLayout></GodRoute>} />
        {/* BILLING & REVENUE OPERATIONS. /god/billing had seven working backend
            routes and NO frontend at all — built, deployed and unreachable.
            Registered here, before the /god/* catch-all, or it would silently
            render the Command Center instead. */}
        <Route path="/god/billing" element={<GodRoute><GodModeLayout><GodBillingOps /></GodModeLayout></GodRoute>} />
        {/* SALES COMPENSATION — the SAME Compensation Command Center the sales
            workspace serves at /sales/compensation, rendered inside the God
            shell so the owner reaches operational compensation from the God
            rail rather than by guessing it lives under Sales Operations.
            One component, one set of endpoints: a second copy would be a
            second place for a total to be computed differently.

            /sales/compensation STAYS. It is how a brand finance user who holds
            sales_comp_view but is not a god_admin reaches the same screen —
            GodRoute would refuse them here, and that is correct. */}
        <Route path="/god/compensation" element={<GodRoute><GodModeLayout><CompensationCommand embedded /></GodModeLayout></GodRoute>} />
        {/* Users & Identity. One row per human, every context on that row —
            see the header of GodUsers.jsx. */}
        <Route path="/god/workspaces" element={<GodRoute><GodModeLayout><Workspaces /></GodModeLayout></GodRoute>} />
        <Route path="/god/users-all" element={<GodRoute><GodModeLayout><GodUsers /></GodModeLayout></GodRoute>} />
        {/* Control-plane diagnostics. GodRoute here is convenience only - the
            endpoint behind it is require_god, so a typed URL is refused by the
            server rather than by the absence of a link. */}
        <Route path="/god/diagnostics/user-access" element={<GodRoute><GodModeLayout><UserAccessDiagnostic /></GodModeLayout></GodRoute>} />
        {/* ══════════════════════════════════════════════════════════════
            THE CUSTOMER APP, ENTERED AS GOD. THE ROUTE THAT NEVER EXISTED.
            ══════════════════════════════════════════════════════════════

            THE BUG THIS FIXES. Four separate call sites navigated here —
            GodCustomers' Enter button, CustomerDetail, the Layout org picker
            and GodShell's Customer App jump — and `/god/customer-app` was
            never registered as a route. Every one of them fell through to the
            `/god/*` catch-all below, which renders the God Command Center.

            So the reported symptom was exact: clicking Enter established the
            organization context correctly (the server call ran, X-Org-Override
            and X-Brand-Override were both set) and then bounced the owner
            straight back to the platform layer, looking for all the world like
            entry had failed. It had not. Only the destination was missing.

            IT RENDERS THE TENANT APPLICATION, NOT A GOD SCREEN. ProtectedRoute
            wraps children in Layout + ContextBanner, which is where "VIEWING
            AS" and EXIT ORGANIZATION VIEW come from, and Overview is the
            tenant's own home. Which organization's data appears is decided by
            X-Org-Override on every request — the durable id set by
            enterCustomer — never by anything in this path.

            NO ORGANIZATION ID IN THE URL, DELIBERATELY. The id lives in the
            override context, so a stale bookmark cannot silently point the
            owner at a different customer than the banner names. Entering
            without a context is caught below and sent back to pick one rather
            than rendering an empty tenant app. */}
        <Route path="/god/customer-app" element={<GodCustomerAppRoute />} />
        {/* Both diagnostics, registered BEFORE the /god/* catch-all - a route
            added after it would silently render the Command Center instead. */}
        <Route path="/god/diagnostics/qualification" element={<GodRoute><GodModeLayout><QualificationDiagnostic /></GodModeLayout></GodRoute>} />
        {/* GOD-07 / VOICE-03: diagnostics + voice config — registered BEFORE /god/* catch-all */}
        <Route path="/god/diagnostics/twilio"    element={<GodRoute><GodModeLayout><GodTwilioDiagnostics /></GodModeLayout></GodRoute>} />
        <Route path="/god/diagnostics/email"     element={<GodRoute><GodModeLayout><GodEmailDiagnostics /></GodModeLayout></GodRoute>} />
        <Route path="/god/diagnostics/job-runs"  element={<GodRoute><GodModeLayout><GodJobRuns /></GodModeLayout></GodRoute>} />
        <Route path="/god/voice"                 element={<GodRoute><GodModeLayout><GodVoiceConfig /></GodModeLayout></GodRoute>} />
        {/* REPORT-02: platform revenue history — registered BEFORE /god/* catch-all */}
        <Route path="/god/revenue-history"       element={<GodRoute><GodModeLayout><GodRevenueHistory /></GodModeLayout></GodRoute>} />
        {/* GOD-09: cross-org lead browser */}
        <Route path="/god/acquisition"           element={<GodRoute><Navigate to="/acquisition-ops" replace /></GodRoute>} />
        <Route path="/god/lead-browser"          element={<GodRoute><GodModeLayout><GodLeadBrowser /></GodModeLayout></GodRoute>} />
        <Route path="/god/lead-intelligence"     element={<GodRoute><GodModeLayout><LeadIntelligence /></GodModeLayout></GodRoute>} />
        {/* Control Room: relay status, timeline, Needs Mike, Give Direction */}
        <Route path="/god/control-room"          element={<GodRoute><GodModeLayout><ControlRoom /></GodModeLayout></GodRoute>} />
        <Route path="/god/launch-board"          element={<GodRoute><GodModeLayout><GodLaunchBoardPage /></GodModeLayout></GodRoute>} />
        <Route path="/god/settings"              element={<GodRoute><GodModeLayout><GodSettingsHub /></GodModeLayout></GodRoute>} />
        {/* GOD-04: platform roadmap board */}
        <Route path="/god/project-command-center" element={<Navigate to="/project-command-center" replace />} />
        <Route path="/god/roadmap"               element={<GodRoute><GodModeLayout><RoadmapBoard /></GodModeLayout></GodRoute>} />
        {/* Customer Launches — the staff view of onboarding intake. Sits in
            God Mode beside the other implementation surfaces rather than
            introducing a separate staff console. */}
        <Route path="/god/launches"              element={<GodRoute><GodModeLayout><GodLaunches /></GodModeLayout></GodRoute>} />
        {/* GOD-08: maintenance ops (booking cleanup, phone audit) */}
        <Route path="/god/maintenance"           element={<GodRoute><GodModeLayout><GodMaintenanceOps /></GodModeLayout></GodRoute>} />
        {/* MANAGE ACCESS, THE DEMO SUITE AND TRAINING — all three registered
            BEFORE the /god/* catch-all, or they would silently render the
            Command Center. `/god/access` with no id is the person picker;
            `/god/access/:userId` is one person's whole footprint. */}
        <Route path="/god/access"                element={<GodRoute><GodModeLayout><GodAccess /></GodModeLayout></GodRoute>} />
        <Route path="/god/access-setup"          element={<GodRoute><GodModeLayout><GodAccessSetup /></GodModeLayout></GodRoute>} />
        {/* ADD A PERSON — before `/god/access/:userId`, so "new" is never read
            as somebody's user id. */}
        <Route path="/god/access/new"            element={<GodRoute><GodModeLayout><GodAddPerson /></GodModeLayout></GodRoute>} />
        <Route path="/god/access/:userId"        element={<GodRoute><GodModeLayout><GodAccess /></GodModeLayout></GodRoute>} />
        {/* PUBLIC INTAKE DESTINATION — where each brand's website leads land.
            Above the /god/* catch-all like its neighbours, or it silently
            renders the Command Center. */}
        <Route path="/god/public-intake"         element={<GodRoute><GodModeLayout><GodPublicIntake /></GodModeLayout></GodRoute>} />
        <Route path="/god/demo-suite"            element={<GodRoute><GodModeLayout><GodDemoSuite /></GodModeLayout></GodRoute>} />
        <Route path="/god/training"              element={<GodRoute><GodModeLayout><GodTraining /></GodModeLayout></GodRoute>} />
        {/* Support Intelligence. MUST stay above the /god/* catch-all below,
            or it silently renders the Command Center instead. */}
        <Route path="/god/support"               element={<GodRoute><GodModeLayout><GodSupport /></GodModeLayout></GodRoute>} />
        {/* AI WORKFORCE (T6) — who the AI employees are, what they may do and
            whether they may run. MUST stay above the /god/* catch-all below,
            or it silently renders the Command Center instead. GodRoute here
            is convenience only — every endpoint behind it is require_god, so
            a typed URL is refused by the server, not by a missing link. */}
        <Route path="/god/ai"                    element={<GodRoute><GodModeLayout><GodAIControl /></GodModeLayout></GodRoute>} />
        <Route path="/god/workforce"             element={<GodRoute><GodModeLayout><GodWorkforce /></GodModeLayout></GodRoute>} />
        {/* AI OPERATIONS (T7) — how an authorized employee reaches the world.
            A SEPARATE SCREEN FROM THE ONE ABOVE ON PURPOSE: one answers "what
            is this employee allowed to be", the other "what did it actually
            do, and what stopped it". Folding them together would put a
            configuration control and an incident read on one page and make
            both harder to trust. Same catch-all rule as Support above. */}
        <Route path="/god/ai-operations"         element={<GodRoute><GodModeLayout><GodAIOperations /></GodModeLayout></GodRoute>} />
        {/* AI WORKFORCE DEPLOYMENT (T8) — what each brand sells, to which
            packages, and where every customer's hired employee has got to.
            A THIRD SCREEN RATHER THAN A TAB ON EITHER OF THE TWO ABOVE: this
            one is about the commercial arrangement and the deployment, which
            is a different question from "what may this employee do" and from
            "what did it try to do". Same catch-all rule as the two above. */}
        <Route path="/god/ai-deployment"         element={<GodRoute><GodModeLayout><GodAIWorkforceBuilder /></GodModeLayout></GodRoute>} />
        <Route path="/god/*" element={<GodRoute><GodModeLayout><GodCommandCenter /></GodModeLayout></GodRoute>} />
        {/* A mistyped or dead URL silently became Overview, which hid genuinely
            broken links from everyone including us. Say what happened. */}
        <Route path="*" element={
          isAuthenticated()
            ? <ProtectedRoute><NotFound path={typeof window !== "undefined" ? window.location.pathname : ""} /></ProtectedRoute>
            : <Navigate to="/login" replace />
        } />
      </Routes>
      </Suspense>
      </PageBoundary>
    </BrowserRouter>
    </ToastProvider>
  )
}
