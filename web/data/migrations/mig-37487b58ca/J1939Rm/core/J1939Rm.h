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

#ifndef I_J1939RM_H
#define I_J1939RM_H

#include "Com_Types.h"
#include "J1939_Types.h"

/******************************************************************************/
/*                 Definition of exported symbolic constants                  */
/******************************************************************************/

/* Priority related constants */
# define J1939RM_DEF_PRIO                       (6u)
# define J1939RM_MAX_PRIO                       (7u)
# define J1939RM_PRIO_MASK                      (0x1Cu)
# define J1939RM_PRIO_BITPOS                    (2u)

/******************************************************************************/
/*                Definition of exported function like macros                 */
/******************************************************************************/

/* Priority decoding and encoding macros */
# define J1939Rm_Get_Prio(priority)             ((uint8) (((priority) & J1939RM_PRIO_MASK) >> J1939RM_PRIO_BITPOS))
# define J1939Rm_Set_Prio(priority)             ((uint8) ((priority) << J1939RM_PRIO_BITPOS))


/******************************************************************************/
/*         Definition of exported types (typedef, enum, struct, union)        */
/******************************************************************************/
typedef uint8 J1939Rm_ExtIdType;

typedef struct J1939Rm_ExtIdInfoType_tag
{
    J1939Rm_ExtIdType ExtIdType;
    uint8 ExtId1;
    uint8 ExtId2;
    uint8 ExtId3;
} J1939Rm_ExtIdInfoType;
/******************************************************************************/
/*                    Declaration of exported variables                       */
/******************************************************************************/

/******************************************************************************/
/*                  Declaration of exported constant data                     */
/******************************************************************************/

/******************************************************************************/
/*               Declaration of exported function prototypes                  */
/******************************************************************************/
extern void J1939Rm_Init(void);
extern void J1939Rm_MainFunction(void);
extern void J1939Rm_TxConfirmation(PduIdType TxPduId);
extern void J1939Rm_RxIndication(PduIdType RxPduId, PduInfoType* PduInfoPtr);
extern Std_ReturnType J1939Rm_SendRequest(uint8 userId, NetworkHandleType channel, uint32 requestedPgn, const J1939Rm_ExtIdInfoType* extIdInfo, uint8 destAddress, uint8 priority, boolean checkTimeout);
extern Std_ReturnType J1939Rm_SendAck(uint8 userId, NetworkHandleType channel, uint32 ackPgn, const J1939Rm_ExtIdInfoType* extIdInfo, J1939Rm_AckCode ackCode, uint8 ackAddress, uint8 priority, boolean broadcast);


#endif  /* I_J1939RM_H */
