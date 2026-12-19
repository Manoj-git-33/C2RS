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
 * <file description>
 *
 * %PCMS_HEADER_SUBSTITUTION_START:%
 * <table border="0" cellspacing="0" cellpadding="0">
 * <tr> <td> Source:   </td> <td> %PM:%                     </td></tr>
 * <tr> <td> Revision: </td> <td> %PR:%                     </td></tr>
 * <tr> <td> Status:   </td> <td> %PS:%                     </td></tr>
 * <tr> <td> Author:   </td> <td> Laszlo Szabo,   ITC-E-SW  </td></tr>
 * <tr> <td> Date:     </td> <td> %PUDT:%                   </td></tr>
 * </table>
 * %PCMS_HEADER_SUBSTITUTION_END:%
 * \n
 * <table border="0" cellspacing="0" cellpadding="0">
 * <tr> <td> COMPONENT: </td> <td> SENT                     </td></tr>
 * <tr> <td> TARGET:    </td> <td> All                      </td></tr>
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
const J1939Rm_RxPduType J1939Rm_RxPduConfig[J1939RM_NUMBER_OF_RX_PDUS] =
{
    /* ChannelId  MetaDataLength  RxPduType            */
    { 0,          4,              J1939RM_PDU_RQST_PDU  },
    { 0,          4,              J1939RM_PDU_RQST_PDU  },  /* EA00: Request  (RQST)   */
    { 0,          4,              J1939RM_PDU_RQST2_PDU },  /* C900: Request2 (RQST2)  */
};

const J1939Rm_UserPgnCfgType J1939Rm_UserPgnConfig[J1939RM_NUMBER_OF_USER_PGNS] =
{
    /* Index  PGN         AckRequested  AckCode                      RequestCalloutFunc       */
  { /*  0 */  0x0FECAUL,  FALSE,        J1939RM_ACK_POSITIVE,        J1939Tp_RequestIndication },
  { /*  1 */  0x0EE00UL,  FALSE,        J1939RM_ACK_POSITIVE,        J1939Nm_RequestIndication },
  { /*  2 */  0x0FF01UL,  FALSE,        J1939RM_ACK_POSITIVE,        Com_RequestIndication     },
  { /*  3 */  0x08000UL,  FALSE,        J1939RM_ACK_POSITIVE,        J1939Tp_RequestIndication },
  { /*  4 */  0x09000UL,  FALSE,        J1939RM_ACK_POSITIVE,        J1939Tp_RequestIndication },
  { /*  5 */  0x07000UL,  FALSE,        J1939RM_ACK_POSITIVE,        Com_RequestIndication     },
  { /*  6 */  0x08A00UL,  TRUE,         J1939RM_ACK_POSITIVE,        Com_RequestIndication     }, /* 8A00: ACK  producing PGN */
  { /*  7 */  0x08B00UL,  TRUE,         J1939RM_ACK_CANNOT_RESPOND,  Com_RequestIndication     }, /* 8B00: BUSY producing PGN */
  { /*  8 */  0x08D00UL,  TRUE,         J1939RM_ACK_ACCESS_DENIED,   Com_RequestIndication     }, /* 8D00: DENY producing PGN */
  { /*  9 */  0x0FF99UL,  FALSE,        J1939RM_ACK_POSITIVE,        J1939Tp_RequestIndication },
};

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


