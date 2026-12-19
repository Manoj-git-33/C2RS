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
 *  <file description>
 *
 * %PCMS_HEADER_SUBSTITUTION_START:%
 * <table border="0" cellspacing="0" cellpadding="0">
 * <tr> <td> Source:   </td> <td> %PM:%                   </td></tr>
 * <tr> <td> Revision: </td> <td> %PR:%                   </td></tr>
 * <tr> <td> Status:   </td> <td> %PS:%                   </td></tr>
 * <tr> <td> Author:   </td> <td> Laszlo Szabo, ITC-E-SW  </td></tr>
 * <tr> <td> Date:     </td> <td> %PUDT:%                 </td></tr>
 * </table>
 * %PCMS_HEADER_SUBSTITUTION_END:%
 * \n
 * <table border="0" cellspacing="0" cellpadding="0">
 * <tr> <td> COMPONENT: </td> <td> SENT   </td></tr>
 * <tr> <td> SCOPE:     </td> <td> Public </td></tr>
 * <tr> <td> TARGET:    </td> <td> All    </td></tr>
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

#define J1939RM_NUMBER_OF_RX_PDUS       3U

#define J1939RM_NUMBER_OF_USER_PGNS     10U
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


typedef enum J1939Rm_RxPduTypeType_tag
{
    J1939RM_PDU_RQST_PDU    = 0,
    J1939RM_PDU_RQST2_PDU,
    J1939RM_PDU_ACKN_PDU
} J1939Rm_RxPduTypeType;

typedef struct J1939Rm_RxPduType_tag
{
    CanChannelIdType ChannelId;
    uint8 MetaDataLength;
    J1939Rm_RxPduTypeType RxPduType;
} J1939Rm_RxPduType;

typedef struct J1939Rm_UserPgnCfgType_tag
{
    uint32 UserPgn;
    boolean AckRequested;
    J1939Rm_AckCode AckCode;
    ComRequestIndicationType RequestCalloutFunc;
} J1939Rm_UserPgnCfgType;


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
extern const J1939Rm_RxPduType J1939Rm_RxPduConfig[J1939RM_NUMBER_OF_RX_PDUS];
extern const J1939Rm_UserPgnCfgType J1939Rm_UserPgnConfig[J1939RM_NUMBER_OF_USER_PGNS];
extern const J1939Rm_PduRoutingTableCfgType J1939Rm_PduRoutingTableCfg[J1939RM_NUMBER_OF_RX_PDUS];
/******************************************************************************/
/*               Declaration of exported function prototypes                  */
/******************************************************************************/


#endif  /* I_J1939RM_CFG_H */
