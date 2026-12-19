/******************************************************************************/
/*                                                                            */
/*   Valeo Auto-Electric Hungary Kft                                          */
/*                                                                            */
/*                                                                            */
/*   All rights reserved. Distribution or duplication without previous        */
/*   written agreement of the owner prohibited.                               */
/*                                                                            */
/******************************************************************************/

/** \file
 *
 * Project-specific configuration of standard component J1939 Request Manager
 *
 * %PCMS_HEADER_SUBSTITUTION_START:%
 * <table border="0" cellspacing="0" cellpadding="0">
 * <tr> <td> Source:   </td> <td> %PM:%                     </td></tr>
 * <tr> <td> Revision: </td> <td> %PR:%                     </td></tr>
 * <tr> <td> Status:   </td> <td> %PS:%                     </td></tr>
 * <tr> <td> Author:   </td> <td> Your Name,   ITC-E-SW  </td></tr>
 * <tr> <td> Date:     </td> <td> %PUDT:%                   </td></tr>
 * </table>
 * %PCMS_HEADER_SUBSTITUTION_END:%
 * \n
 * <table border="0" cellspacing="0" cellpadding="0">
 * <tr> <td> COMPONENT: </td> <td> J1939RM   </td></tr>
 * <tr> <td> SCOPE:     </td> <td> Component </td></tr>
 * <tr> <td> TARGET:    </td> <td> Template  </td></tr>
 * </table>
 */

/******************************************************************************/
/*                Include common and project definition header                */
/******************************************************************************/


/******************************************************************************/
/*                      Include headers of the component                      */
/******************************************************************************/


/******************************************************************************/
/*                            Include other headers                           */
/******************************************************************************/
#include "J1939Rm_cfg.h"

/******************************************************************************/
/*                   Definition of local symbolic constants                   */
/******************************************************************************/


/******************************************************************************/
/*                  Definition of local function like macros                  */
/******************************************************************************/


/******************************************************************************/
/*          Definition of local types (typedef, enum, struct, union)          */
/******************************************************************************/


/******************************************************************************/
/*                       Definition of local variables                        */
/******************************************************************************/


/******************************************************************************/
/*                     Definition of local constant data                      */
/******************************************************************************/


/******************************************************************************/
/*                      Definition of exported variables                      */
/******************************************************************************/


/******************************************************************************/
/*                    Definition of exported constant data                    */
/******************************************************************************/

/**
 * @brief Configuration array for J1939 Request Manager receive PDUs
 * 
 * This array defines the configuration for each receive PDU in the J1939 Request Manager.
 * Each entry contains:
 * - ChannelId: The CAN channel on which the PDU is received (0 = first CAN channel)
 * - MetaDataLength: Length of metadata for the PDU (typically 4 bytes for J1939)
 * - RxPduType: Type of PDU (RQST_PDU, RQST2_PDU, or ACKN_PDU)
 *
 * The array size is determined by J1939RM_NUMBER_OF_RX_PDUS.
 * 
 * User Configurable: Yes
 */
const J1939Rm_RxPduType J1939Rm_RxPduConfig[J1939RM_NUMBER_OF_RX_PDUS] =
{
    /* ChannelId  MetaDataLength  RxPduType            */
    { 0,          4,              J1939RM_PDU_RQST_PDU  },
    { 0,          4,              J1939RM_PDU_RQST_PDU  },  /* EA00: Request  (RQST)   */
    { 0,          4,              J1939RM_PDU_RQST2_PDU },  /* C900: Request2 (RQST2)  */
};

/**
 * @brief Configuration array for user Parameter Group Numbers (PGNs)
 * 
 * This array defines the configuration for each user PGN that can be requested.
 * Each entry contains:
 * - PGN: The actual Parameter Group Number value (identifier)
 * - AckRequested: Whether an acknowledgment is required when this PGN is requested
 * - AckCode: The acknowledgment code to use when responding to a request
 * - RequestCalloutFunc: Function to call when this PGN is requested
 *
 * The array size is determined by J1939RM_NUMBER_OF_USER_PGNS.
 * 
 * User Configurable: Yes
 */
const J1939Rm_UserPgnCfgType J1939Rm_UserPgnConfig[J1939RM_NUMBER_OF_USER_PGNS] =
{
    /* Index  PGN         AckRequested  AckCode                      RequestCalloutFunc       */
  { /*  0 */  0x0FECAUL,  FALSE,        J1939RM_ACK_POSITIVE,        J1939Tp_RequestIndication },
  { /*  1 */  0x0EE00UL,  FALSE,        J1939RM_ACK_POSITIVE,        J1939Nm_RequestIndication },
};

/**
 * @brief Configuration array for PDU routing table
 * 
 * This array defines the routing information for each PDU in the J1939 Request Manager.
 * Each entry contains:
 * - LowerLevelPduId: The lower level PDU ID used for transmitting responses
 *   (index into CanIf_TxPduConfig[] used as first argument of PduR_J1939RmTransmit())
 *
 * The array size is determined by J1939RM_NUMBER_OF_RX_PDUS.
 * 
 * User Configurable: Yes
 */
const J1939Rm_PduRoutingTableCfgType J1939Rm_PduRoutingTableCfg[J1939RM_NUMBER_OF_RX_PDUS] =
{
    /* LowerLevelPduId: index of CanIf_TxPduConfig[] used as 1st argument of PduR_J1939RmTransmit() */
    {    3    },    /*  3 E800: RM Acknowledgment (ACKM) */
    {    3    },    /*  3 E800: RM Acknowledgment (ACKM) */
    {    3    },    /* 12 CA00: Transfer (XFER)          */
};

/******************************************************************************/
/*                  Declaration of local function prototypes                  */
/******************************************************************************/


/******************************************************************************/
/*                       Definition of local functions                        */
/******************************************************************************/


