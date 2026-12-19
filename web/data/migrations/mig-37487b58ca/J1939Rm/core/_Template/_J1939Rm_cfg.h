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
 *  Project-specific configuration of standard component J1939 Request Manager
 *
 * %PCMS_HEADER_SUBSTITUTION_START:%
 * <table border="0" cellspacing="0" cellpadding="0">
 * <tr> <td> Source:   </td> <td> %PM:%                   </td></tr>
 * <tr> <td> Revision: </td> <td> %PR:%                   </td></tr>
 * <tr> <td> Status:   </td> <td> %PS:%                   </td></tr>
 * <tr> <td> Author:   </td> <td> Your Name, ITC-E-SW  </td></tr>
 * <tr> <td> Date:     </td> <td> %PUDT:%                 </td></tr>
 * </table>
 * %PCMS_HEADER_SUBSTITUTION_END:%
 * \n
 * <table border="0" cellspacing="0" cellpadding="0">
 * <tr> <td> COMPONENT: </td> <td> J1939RM   </td></tr>
 * <tr> <td> SCOPE:     </td> <td> Component </td></tr>
 * <tr> <td> TARGET:    </td> <td> Template  </td></tr>
 * </table>
 */

#ifndef I_J1939RM_CFG_H
#define I_J1939RM_CFG_H


#include "Com_Types.h"
#include "J1939_Types.h"
#include "J1939Nm.h"
#include "Com.h"
#include "J1939Tp.h"
/******************************************************************************/
/*                 Definition of exported symbolic constants                  */
/******************************************************************************/

/**
 * @brief Total number of J1939 Request Manager receive PDUs configured in the system
 * 
 * This define specifies the number of Protocol Data Units (PDUs) that the J1939 
 * Request Manager will handle for receiving messages. It determines the size of 
 * the J1939Rm_RxPduConfig array.
 * 
 * User Configurable: Yes
 */
#define J1939RM_NUMBER_OF_RX_PDUS       3U

/**
 * @brief Total number of user Parameter Group Numbers (PGNs) configured in the system
 * 
 * This define specifies the number of PGNs that the J1939 Request Manager will handle.
 * It determines the size of the J1939Rm_UserPgnConfig array which contains configuration
 * for each PGN that can be requested.
 * 
 * User Configurable: Yes
 */
#define J1939RM_NUMBER_OF_USER_PGNS     2U

/******************************************************************************/
/*                Definition of exported function like macros                 */
/******************************************************************************/

#define J1939Rm_GetRxPduConfig()            J1939Rm_RxPduConfig
#define J1939Rm_GetRxPduType(index)         J1939Rm_GetRxPduConfig()[index].RxPduType
#define J1939Rm_GetRxPduChannelId(index)    J1939Rm_GetRxPduConfig()[index].ChannelId

#define J1939Rm_GetPduRoutingTableCfg()     J1939Rm_PduRoutingTableCfg
#define J1939Rm_GetLowerLevelPduId(index)   J1939Rm_GetPduRoutingTableCfg()[index].LowerLevelPduId

#define J1939Rm_GetUserPgnConfig()              J1939Rm_UserPgnConfig
#define J1939Rm_GetUserPgnPgnValue(index)       J1939Rm_GetUserPgnConfig()[index].UserPgn
#define J1939Rm_GetUserPgnAckRequested(index)   J1939Rm_GetUserPgnConfig()[index].AckRequested
#define J1939Rm_GetUserPgnAckCode(index)        J1939Rm_GetUserPgnConfig()[index].AckCode
#define J1939Rm_GetUserPgnCalloutFunc(index)    J1939Rm_GetUserPgnConfig()[index].RequestCalloutFunc

/******************************************************************************/
/*         Definition of exported types (typedef, enum, struct, union)        */
/******************************************************************************/

/**
 * @brief Enumeration of J1939 Request Manager PDU types
 * 
 * This enum defines the different types of PDUs that can be handled by the
 * J1939 Request Manager:
 * - RQST_PDU: Standard request PDU (PGN 0xEA00)
 * - RQST2_PDU: Extended request PDU (PGN 0xC900)
 * - ACKN_PDU: Acknowledgment PDU
 */
typedef enum J1939Rm_RxPduTypeType_tag
{
    J1939RM_PDU_RQST_PDU    = 0,
    J1939RM_PDU_RQST2_PDU,
    J1939RM_PDU_ACKN_PDU
} J1939Rm_RxPduTypeType;

/**
 * @brief Structure defining configuration for a J1939 Request Manager receive PDU
 * 
 * This structure contains configuration parameters for a single receive PDU:
 * - ChannelId: The CAN channel on which this PDU is received
 * - MetaDataLength: Length of metadata for this PDU
 * - RxPduType: Type of this PDU (RQST, RQST2, or ACKN)
 */
typedef struct J1939Rm_RxPduType_tag
{
    CanChannelIdType ChannelId;
    uint8 MetaDataLength;
    J1939Rm_RxPduTypeType RxPduType;
} J1939Rm_RxPduType;

/**
 * @brief Structure defining configuration for a user Parameter Group Number (PGN)
 * 
 * This structure contains configuration parameters for a single user PGN:
 * - UserPgn: The actual PGN value
 * - AckRequested: Whether an acknowledgment is required when this PGN is requested
 * - AckCode: The acknowledgment code to use when responding to a request
 * - RequestCalloutFunc: Function to call when this PGN is requested
 */
typedef struct J1939Rm_UserPgnCfgType_tag
{
    uint32 UserPgn;
    boolean AckRequested;
    J1939Rm_AckCode AckCode;
    ComRequestIndicationType RequestCalloutFunc;
} J1939Rm_UserPgnCfgType;

/**
 * @brief Structure defining PDU routing table configuration
 * 
 * This structure contains routing information for a PDU:
 * - LowerLevelPduId: The lower level PDU ID used for transmitting responses
 *   (index into CanIf_TxPduConfig[] used as first argument of PduR_J1939RmTransmit())
 */
typedef struct J1939Rm_PduRoutingTableCfgType_tag
{
    PduIdType LowerLevelPduId;
} J1939Rm_PduRoutingTableCfgType;

/******************************************************************************/
/*                    Declaration of exported variables                       */
/******************************************************************************/

/******************************************************************************/
/*                  Declaration of exported constant data                     */
/******************************************************************************/

/**
 * @brief Array of J1939 Request Manager receive PDU configurations
 * 
 * This array contains configuration for all receive PDUs in the system.
 * Size is determined by J1939RM_NUMBER_OF_RX_PDUS.
 */
extern const J1939Rm_RxPduType J1939Rm_RxPduConfig[J1939RM_NUMBER_OF_RX_PDUS];

/**
 * @brief Array of user PGN configurations
 * 
 * This array contains configuration for all user PGNs in the system.
 * Size is determined by J1939RM_NUMBER_OF_USER_PGNS.
 */
extern const J1939Rm_UserPgnCfgType J1939Rm_UserPgnConfig[J1939RM_NUMBER_OF_USER_PGNS];

/**
 * @brief Array of PDU routing table configurations
 * 
 * This array contains routing information for all PDUs in the system.
 * Size is determined by J1939RM_NUMBER_OF_RX_PDUS.
 */
extern const J1939Rm_PduRoutingTableCfgType J1939Rm_PduRoutingTableCfg[J1939RM_NUMBER_OF_RX_PDUS];

/******************************************************************************/
/*               Declaration of exported function prototypes                  */
/******************************************************************************/


#endif  /* I_J1939RM_CFG_H */
