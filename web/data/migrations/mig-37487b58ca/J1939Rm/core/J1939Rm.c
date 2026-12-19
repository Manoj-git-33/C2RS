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
 * J1939 Request Manager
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
#include "common.h"
#include "J1939Rm.h"

/******************************************************************************/
/*                      Include headers of the component                      */
/******************************************************************************/
#include "J1939Rm_cfg.h"

/******************************************************************************/
/*                            Include other headers                           */
/******************************************************************************/
#include "J1939Nm.h"
#include "J1939Dcm.h"
#include "J1939Tp.h"
#include "PduR.h"
#include "Com.h"
#include "device_registers.h"

/******************************************************************************/
/*                   Definition of local symbolic constants                   */
/******************************************************************************/
#define J1939_BROADCAST_ADDRESS             0xFF
#define J1939_NULL_ADDRESS                  0xFE

#define J1939RM_PGN_AC                      (0x0EE00U)
#define J1939RM_PGN_TEST                    (0x0E200U)
#define J1939RM_PGN_DM2                     (0xFECB00)
#define J1939RM_PGN_DM3                     (0xFECC00)
#define J1939RM_PGN_DM11                    (0xFED300)
#define J1939RM_PGN_ACK                     (0x00E800)

#define J1939RM_RQST_PGN_LO_BYTE            (0U)
#define J1939RM_RQST_PGN_MD_BYTE            (1U)
#define J1939RM_RQST_PGN_HI_BYTE            (2U)

/* Request2 (RQST2) byte 4 - Special Instructions (e.g. Use Transfer PGN) */
#define J1939RM_RQST2_SI                    (3U)

/* Request2 (RQST2) byte 4 "Use Transfer PGN" mask */
#define J1939RM_RQST2_SI_XFER_MASK          (0x03u)


# define J1939RM_METADATA_SIZE              (4u)
# define J1939RM_METADATA_SA_POS            (0u)
# define J1939RM_METADATA_DA_POS            (1u)
# define J1939RM_METADATA_3RD_POS           (3u)


#define J1939RM_RQST_PGN_LENGTH             (3U)

#define J1939RM_RQST_SRC_ADDR_POS           (J1939RM_RQST_PGN_LENGTH + J1939RM_METADATA_SA_POS)
#define J1939RM_RQST_DST_ADDR_POS           (J1939RM_RQST_PGN_LENGTH + J1939RM_METADATA_DA_POS)
#define J1939RM_RQST_3RD_BYTE_POS           (J1939RM_RQST_PGN_LENGTH + J1939RM_METADATA_3RD_POS)

#define J1939RM_ACKN_PGN_LENGTH             (8U)
#define J1939RM_ACKN_META_LENGTH            (4U)

#define J1939RM_ACKN_META_DATA_0            (0U)
#define J1939RM_ACKN_META_DATA_1            (1U)
#define J1939RM_ACKN_META_DATA_2            (2U)
#define J1939RM_ACKN_META_DATA_3            (3U)

/* Negative Acknowledgement frame bytes */
#define J1939RM_ACK_CONTROL_BYTE            0x00
#define J1939RM_ACK_GROUP_FUNCTION          0x01
#define J1939RM_ACK_RESERVED_BYTE1          0x02
#define J1939RM_ACK_RESERVED_BYTE2          0x03
#define J1939RM_ACK_ADDRESS                 0x04
#define J1939RM_ACK_REQUESTED_PGN_BYTE1     0x05
#define J1939RM_ACK_REQUESTED_PGN_BYTE2     0x06
#define J1939RM_ACK_REQUESTED_PGN_BYTE3     0x07

/* temporary solution - only to be compatible with autosar interface */
#define NODE_ID                             (0)
/******************************************************************************/
/*                  Definition of local function like macros                  */
/******************************************************************************/

#define J1939Rm_GetInitialized()        J1939Rm_ModuleInitialized
#define J1939Rm_SetInitialized()        J1939Rm_GetInitialized() = TRUE

#define J1939Rm_GetAckIsPending()       J1939Rm_AckIsPending
#define J1939Rm_SetAckIsPending()       J1939Rm_AckIsPending = TRUE
#define J1939Rm_ClearAckIsPending()     J1939Rm_AckIsPending = FALSE

#define J1939Rm_GetAckPduBuffer()       J1939Rm_AckBuffer
#define J1939Rm_GetAckPduMetaData()     J1939Rm_AckMetaData
/******************************************************************************/
/*          Definition of local types (typedef, enum, struct, union)          */
/******************************************************************************/


/******************************************************************************/
/*                       Definition of local variables                        */
/******************************************************************************/
boolean J1939Rm_ModuleInitialized = FALSE;
boolean J1939Rm_AckIsPending = FALSE;

uint8 J1939Rm_AckBuffer[8];
uint8 J1939Rm_AckMetaData[4];
/******************************************************************************/
/*                     Definition of local constant data                      */
/******************************************************************************/


/******************************************************************************/
/*                      Definition of exported variables                      */
/******************************************************************************/


/******************************************************************************/
/*                    Definition of exported constant data                    */
/******************************************************************************/


/******************************************************************************/
/*                  Declaration of local function prototypes                  */
/******************************************************************************/
static void J1939Rm_ProcessReceivedRequest(CanChannelIdType channelIndex, PduInfoType *pduInfo);
static void J1939Rm_SendAcknowledgment(void);
static void J1939Rm_ProcessComRequest(uint32 requestPgn, uint8 srcAddr, uint8 destAddr);
/******************************************************************************/
/*                       Definition of local functions                        */
/******************************************************************************/
/*-----------------------------------------------------------------------------------------------*/
static void J1939Rm_ProcessComRequest(uint32 requestPgn, uint8 srcAddr, uint8 destAddr)
{
    uint8 metaData[J1939RM_METADATA_SIZE];

    metaData[J1939RM_METADATA_SA_POS] = srcAddr;
    metaData[J1939RM_METADATA_DA_POS] = destAddr;

    Com_TriggerIPDUSendWithMetaData(0x09, (uint8 *)&metaData);
}
/*-----------------------------------------------------------------------------------------------*/
static void J1939Rm_SendAcknowledgment(void)
{
    PduInfoType ackPdu;

    ackPdu.SduLength = 8U;
    ackPdu.SduDataPtr = J1939Rm_GetAckPduBuffer();
    ackPdu.MetaDataPtr = J1939Rm_GetAckPduMetaData();
    uint8 routeIdx = 0u;

    PduR_J1939RmTransmit(J1939Rm_GetLowerLevelPduId(routeIdx), &ackPdu);

    J1939Rm_ClearAckIsPending();
}
/*-----------------------------------------------------------------------------------------------*/
static void J1939Rm_ProcessReceivedRequest(CanChannelIdType channelIndex, PduInfoType *pduInfo)
{
    uint8 nodeChannel = 0;

    uint8 srcAddress;
    uint8 dstAddress;
    uint8 priority;
    uint8 nodeAddress;
    uint32 requestPgn;
    uint8 userPgnIdx;
    J1939Rm_AckCode ackCode;

    requestPgn  = pduInfo->SduDataPtr[J1939RM_RQST_PGN_HI_BYTE] << 16U;
    requestPgn |= pduInfo->SduDataPtr[J1939RM_RQST_PGN_MD_BYTE] << 8U;
    requestPgn |= pduInfo->SduDataPtr[J1939RM_RQST_PGN_LO_BYTE] << 0U;

    srcAddress = pduInfo->MetaDataPtr[J1939RM_METADATA_SA_POS];
    dstAddress = pduInfo->MetaDataPtr[J1939RM_METADATA_DA_POS];

    /* Byte 3 of CanId contains the 3-bits Priority among others like: EDP, DP bits */
    priority = J1939Rm_Get_Prio(pduInfo->MetaDataPtr[J1939RM_METADATA_3RD_POS]);

    nodeAddress = J1939Nm_GetNodeChannelSourceAddress(nodeChannel);

    if  (  ((dstAddress == nodeAddress) || (dstAddress == J1939_BROADCAST_ADDRESS))
        && (srcAddress != J1939_NULL_ADDRESS)
        )
    {

        /* Search for the user pgn configuration index */
        for (userPgnIdx = 0; userPgnIdx < J1939RM_NUMBER_OF_USER_PGNS; userPgnIdx++)
        {
            if (J1939Rm_GetUserPgnPgnValue(userPgnIdx) == requestPgn)
            {
                break;
            }
        }

        /* No user pgn has been found - send NACK is the DA is not global */
        if (userPgnIdx == J1939RM_NUMBER_OF_USER_PGNS)
        {
            if (dstAddress == nodeAddress)
            {
                J1939Rm_SendAck(0u, 0u, requestPgn, NULL_PTR, J1939RM_ACK_NEGATIVE, srcAddress, 6, TRUE);
            }
        }
        else
        {
            if (J1939Rm_GetUserPgnCalloutFunc(userPgnIdx) != NULL_PTR)
            {
                if (J1939Rm_GetUserPgnCalloutFunc(userPgnIdx) (channelIndex, requestPgn, srcAddress, dstAddress, priority) == E_OK)
                {
                    if (J1939Rm_GetUserPgnAckRequested(userPgnIdx))
                    {
                        ackCode = J1939Rm_GetUserPgnAckCode(userPgnIdx);
                        J1939Rm_SendAck(0u, 0u, requestPgn, NULL_PTR, ackCode, srcAddress, 6, TRUE);
                    }
                }
                else
                {
                    J1939Rm_SendAck(0u, 0u, requestPgn, NULL_PTR, J1939RM_ACK_NEGATIVE, srcAddress, 6, TRUE);
                }
            }
        }
    }
}
/*-----------------------------------------------------------------------------------------------*/
/******************************************************************************/
/*                       Definition of global functions                       */
/******************************************************************************/
Std_ReturnType J1939Rm_SendAck(uint8 userId, NetworkHandleType channel, uint32 ackPgn, const J1939Rm_ExtIdInfoType* extIdInfo, J1939Rm_AckCode ackCode, uint8 ackAddress, uint8 priority, boolean broadcast)
{

    Std_ReturnType retVal = E_OK;

    if (ackAddress != J1939_BROADCAST_ADDRESS)
    {
        if (J1939Rm_GetAckIsPending() == FALSE)
        {
            /* Set control byte */
            J1939Rm_AckBuffer[J1939RM_ACK_CONTROL_BYTE] = ackCode;

            /* Group Function */
            J1939Rm_AckBuffer[J1939RM_ACK_GROUP_FUNCTION] = 0xFF;

            /* Reserved bytes shall be set to FF according to the standard */
            J1939Rm_AckBuffer[J1939RM_ACK_RESERVED_BYTE1] = 0xFF;
            J1939Rm_AckBuffer[J1939RM_ACK_RESERVED_BYTE2] = 0xFF;

            /* Set destination address */
            J1939Rm_AckBuffer[J1939RM_ACK_ADDRESS] = ackAddress;

            /* Set requested PGN */
            J1939Rm_AckBuffer[J1939RM_ACK_REQUESTED_PGN_BYTE1] = ackPgn & 0xFFU;
            J1939Rm_AckBuffer[J1939RM_ACK_REQUESTED_PGN_BYTE2] = (ackPgn & 0xFF00U) >> 8U;
            J1939Rm_AckBuffer[J1939RM_ACK_REQUESTED_PGN_BYTE3] = (ackPgn & 0xFF0000U) >> 16U;

            if (TRUE == broadcast)
            {
                /* DA = broadcast address destination - BAM response */
                J1939Rm_AckMetaData[J1939RM_ACKN_META_DATA_1] = BROADCAST_ADDRESS;
            }
            else
            {
                /* DA = ackAddress destination - P2P response */
                J1939Rm_AckMetaData[J1939RM_ACKN_META_DATA_1] = ackAddress;
            }

            J1939Rm_SetAckIsPending();
        }
    }

    return retVal;
}
/*-----------------------------------------------------------------------------------------------*/
Std_ReturnType J1939Rm_SendRequest(uint8 userId, NetworkHandleType channel, uint32 requestedPgn, const J1939Rm_ExtIdInfoType* extIdInfo, uint8 destAddress, uint8 priority, boolean checkTimeout)
{
    Std_ReturnType retVal = E_OK;

    return retVal;
}
/*-----------------------------------------------------------------------------------------------*/
void J1939Rm_TxConfirmation(PduIdType TxPduId)
{
    /*  The J1939 Request Manager shall use the J1939Rm_-
        TxConfirmation with result E_OK of the associated I-PDU to trigger transmission of
        pending Request*/
}

/*-----------------------------------------------------------------------------------------------*/
void J1939Rm_RxIndication(PduIdType RxPduId, PduInfoType* PduInfoPtr)
{
    CanChannelIdType channelIndex = J1939Rm_GetRxPduChannelId(RxPduId);
    J1939Rm_RxPduTypeType rxPduType = J1939Rm_GetRxPduType(RxPduId);

    uint32 requestPgn  = PduInfoPtr->SduDataPtr[J1939RM_RQST_PGN_HI_BYTE] << 16U;
           requestPgn |= PduInfoPtr->SduDataPtr[J1939RM_RQST_PGN_MD_BYTE] << 8U;
           requestPgn |= PduInfoPtr->SduDataPtr[J1939RM_RQST_PGN_LO_BYTE] << 0U;
    uint8 ackAddress = 0U;
    boolean useXferPgn = FALSE;

    switch (rxPduType)
    {
        case J1939RM_PDU_RQST_PDU:
            /* EA00: Request (RQST) */
            J1939Rm_ProcessReceivedRequest(channelIndex, PduInfoPtr);
            break;
        case J1939RM_PDU_RQST2_PDU:
            /* C900: Request2 (RQST2) */
            /* Check if "Use Transfer PGN" was requested */
            useXferPgn = ((PduInfoPtr->SduDataPtr[J1939RM_RQST2_SI] & J1939RM_RQST2_SI_XFER_MASK) == 1u);
            if (useXferPgn)
            {
                /* ackAddress - address from where we received this RQST2 request */
                ackAddress = PduInfoPtr->MetaDataPtr[J1939RM_METADATA_SA_POS];
                J1939Rm_SendAck(0, 0, requestPgn, NULL_PTR, J1939RM_ACK_NEGATIVE, ackAddress, 6, TRUE);
            }
            else
            {
                /* SA */
                PduInfoPtr->SduDataPtr[3] = PduInfoPtr->MetaDataPtr[J1939RM_METADATA_SA_POS];
                /* DA */
                PduInfoPtr->SduDataPtr[4] = PduInfoPtr->MetaDataPtr[J1939RM_METADATA_DA_POS];
                J1939Rm_ProcessReceivedRequest(channelIndex, PduInfoPtr);
            }

            break;

        default:
            break;
    }
}
/*-----------------------------------------------------------------------------------------------*/
void J1939Rm_MainFunction(void)
{
    if (J1939Rm_GetAckIsPending() == TRUE)
    {
        J1939Rm_SendAcknowledgment();
    }
}
/*-----------------------------------------------------------------------------------------------*/
void J1939Rm_Init(void)
{
    J1939Rm_SetInitialized();
}
/*-----------------------------------------------------------------------------------------------*/
